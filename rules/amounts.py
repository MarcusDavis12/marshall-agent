"""Turn a drug and its directions into milligrams per dose and per day."""

import re
from dataclasses import dataclass, field

from rules import policy
from rules.context import Med
from rules.directions import Phase
from tools.store import store


@dataclass(frozen=True)
class Step:
    """The most the patient could take in one phase of the directions."""

    mg: dict[str, float]  # per dose, by ingredient
    per_day: float | None  # None: "as needed" with no limit
    daily_units: float | None
    days: float | None
    one_time: bool
    prn: bool
    # Per dose, for products that are not measured in mg: "units", "mEq", "g" of a gel, and
    # "each" for a count of tablets or patches.
    other: dict[str, float] = field(default_factory=dict)

    def daily_mg(self, ingredient: str) -> float | None:
        return self.mg[ingredient] * self.per_day if self.per_day else None

    def daily_other(self) -> tuple[str, float] | None:
        """Insulin units or mEq a day."""
        kind = next((k for k in ("units", "mEq") if k in self.other), None)
        return (kind, self.other[kind] * self.per_day) if kind and self.per_day else None


@dataclass
class Amounts:
    steps: list[Step] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # why the dose is not certain

    def daily_mg(self, ingredient: str) -> float | None:
        """The highest daily amount in any step, or None if any step is unknown."""
        totals = [s.daily_mg(ingredient) if ingredient in s.mg else None for s in self.steps]
        return max(totals) if totals and None not in totals else None


def amount_text(mg: float) -> str:
    return f"{mg:g} mg" if mg >= 1 else f"{mg * 1000:g} mcg"


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= policy.STATED_MG_TOLERANCE * max(a, b)


def mg_per_unit(med: Med) -> dict[str, float]:
    """Ingredient amounts per tablet, mL or puff. A strength that is not in the table is used as
    written, so that a tenfold error is still measured."""
    lookup = med.lookup
    if lookup.unit == "patch":
        return {}  # a patch is labeled by what it releases in a day
    if lookup.amount_mg_per_unit:
        return lookup.amount_mg_per_unit
    names = lookup.ingredients
    if len(lookup.stated_mg) == 1:
        if len(names) == 1:
            return {names[0]: lookup.stated_mg[0]}
        if _strength_is_total(med):
            return {n: lookup.stated_mg[0] / len(names) for n in names}
    if not lookup.stated_mg and len(names) == 1 and names[0] in policy.PACK_STRENGTH_MG:
        pattern, strength = policy.PACK_STRENGTH_MG[names[0]]
        if re.search(pattern, med.text.lower()):
            return {names[0]: strength}
    return {}


def _strength_is_total(med: Med) -> bool:
    row = store().get(med.lookup.record_ids[0])
    return row is not None and row.data.get("strength_basis") == "total"


def _strength(med: Med) -> tuple[float, str] | None:
    """A strength in units or mEq, per tablet or per mL."""
    text = (med.lookup.other_strength or "").replace(",", "")
    if match := re.fullmatch(r"([\d.]+) (units|mEq)(?:/mL)?", text):
        return float(match[1]), match[2]
    return None


def counts_units(med: Med) -> bool:
    """False if a quantity may count inhalers, pens or tubes instead of doses or mL."""
    lookup = med.lookup
    return lookup.unit not in ("actuation", "injection", "gram") and med.route != "subcutaneous"


def _wrong_unit(med: Med, phase: Phase) -> bool:
    made_as = {
        "mL": {"mL"},
        "actuation": {"puff", "spray"},
        "injection": {"injection"},
        "patch": {"patch"},
        "gram": set(),
        **dict.fromkeys(("tablet", "capsule", "insert", "suppository"), {"solid"}),
    }
    if phase.unit in ("units", "mEq"):
        measured = any(
            phase.unit in ceiling
            for (name, _), ceiling in policy.PLAUSIBLE_CEILINGS.items()
            if name in med.lookup.ingredients
        )
        return not measured
    actual = made_as.get(med.lookup.unit or "")
    return phase.unit is not None and actual is not None and phase.unit not in actual


def _other_amounts(med: Med, phase: Phase, units: float | None) -> dict[str, float]:
    if phase.unit in ("units", "mEq"):
        return {phase.unit: phase.units}
    if med.lookup.unit == "gram":
        return {"g": max(phase.stated_mg) / 1000} if phase.stated_mg and not units else {}
    if not units:
        return {}
    other = {} if phase.unit == "mL" else {"each": units}
    if strength := _strength(med):
        other[strength[1]] = units * strength[0]
    return other


def _dose(med: Med, phase: Phase, unit_mg: dict[str, float], problems: list[str]) -> Step | None:
    names = med.lookup.ingredients
    units = phase.units
    pen_volume = med.lookup.unit == "injection" and phase.unit == "mL" and phase.stated_mg
    if units and _wrong_unit(med, phase) and not pen_volume:
        problems.append("the directions use a different dose form from the product")
        return None
    strength = _strength(med)
    if phase.unit in ("units", "mEq"):  # "20 units" of a 100 units/mL insulin is 0.2 mL
        units = units / strength[0] if strength and strength[1] == phase.unit else None
    if pen_volume:
        units = None  # "0.5 mg (0.37 mL)": the mg is the dose
    other = _other_amounts(med, phase, units)
    if (
        phase.mg_per_ml
        and unit_mg
        and not any(_close(phase.mg_per_ml, v) for v in unit_mg.values())
    ):
        problems.append("the strength in the directions differs from the product")

    stated = max(phase.stated_mg, default=None)
    for strength in phase.tablet_mg:
        if unit_mg and not any(
            _close(strength, a) for a in (*unit_mg.values(), sum(unit_mg.values()))
        ):
            problems.append(
                f"the directions name a {strength:g} mg tablet, which is not this product"
            )
        elif not unit_mg and len(names) == 1:
            unit_mg = {names[0]: strength}
    if units and unit_mg:
        mg = {n: units * amount for n, amount in unit_mg.items()}
        if stated is not None:
            sizes = [units, phase.units_min or units]
            written = [*unit_mg.values(), sum(unit_mg.values())]
            if not any(_close(stated, size * amount) for size in sizes for amount in written):
                problems.append(
                    f"the directions say {stated:g} mg, but {units:g} unit(s) of this product "
                    f"is {sum(mg.values()):g} mg"
                )
                if len(mg) == 1 and stated > sum(mg.values()):
                    mg = {names[0]: stated}  # check the higher reading
    elif other and (not stated or "g" in other):
        mg = {}
    elif stated is not None and (units is None or units == 1):
        if len(names) == 1:
            mg = {names[0]: stated}
        elif _strength_is_total(med):
            mg = {n: stated / len(names) for n in names}
        else:
            ratio = next((stated / a for a in unit_mg.values() if _close(stated, a)), None)
            if ratio is None:
                problems.append("the mg dose does not say which ingredient it means")
                return None
            mg = dict(unit_mg)
        first = next(iter(mg))
        units = mg[first] / unit_mg[first] if unit_mg.get(first) else None
    else:
        problems.append("the strength is not written")
        return None

    if med.lookup.unit == "injection" and units and units > policy.MAX_INJECTIONS_PER_DOSE:
        problems.append(f"one dose would take {units:g} injections of this product")

    per_day = phase.doses_per_day
    if phase.units and phase.daily_units:
        per_day = phase.daily_units / phase.units
    if per_day is None:
        per_day = next(
            (policy.PRN_DOSES_PER_DAY[n] for n in names if n in policy.PRN_DOSES_PER_DAY), None
        )
        if per_day is None:
            problems.append('"as needed" is written with no limit on how often')
    limit = med.directions.max_daily_mg
    target = "acetaminophen" if "acetaminophen" in mg else names[0]
    slack = 1 if med.directions.prn else policy.DAILY_LIMIT_SLACK
    least = 0 if med.directions.prn else phase.doses_per_day_min * mg.get(target, 0)
    if limit and target not in mg:
        problems.append("the daily limit in the directions cannot be compared with this product")
        return None
    if limit and (mg[target] > limit or least > limit * slack):
        problems.append("the daily limit in the directions contradicts the dose or schedule")
    elif limit:
        per_day = min(per_day or limit / mg[target], limit / mg[target])
    return Step(
        mg=mg,
        per_day=per_day,
        daily_units=units * per_day if units and per_day else None,
        days=phase.days,
        one_time=phase.one_time,
        prn=med.directions.prn,
        other=other,
    )


def amounts(med: Med) -> Amounts:
    """Doses for each phase, with every reason they might be wrong."""
    result = Amounts()
    if not med.known:
        result.problems.append("the drug is not in the drug table")
        return result
    if med.directions is None:
        result.problems.append("no directions are recorded")
        return result
    if med.directions.status == "not_parsed":
        result.problems.append(f"the directions cannot be read ({med.directions.reason})")
        return result
    unit_mg = mg_per_unit(med)
    for phase in med.directions.phases:
        step = _dose(med, phase, unit_mg, result.problems)
        if step:
            result.steps.append(step)
    result.problems = list(dict.fromkeys(result.problems))
    return result
