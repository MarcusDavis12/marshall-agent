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

    def daily_mg(self, ingredient: str) -> float | None:
        return self.mg[ingredient] * self.per_day if self.per_day else None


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


def _wrong_unit(med: Med, phase: Phase) -> bool:
    made_as = {"mL": "mL", "actuation": "puff", "tablet": "solid", "capsule": "solid"}
    actual = made_as.get(med.lookup.unit or "")
    return phase.unit is not None and actual is not None and phase.unit != actual


def _dose(med: Med, phase: Phase, unit_mg: dict[str, float], problems: list[str]) -> Step | None:
    names = med.lookup.ingredients
    units = phase.units
    if units and _wrong_unit(med, phase):
        problems.append("the directions use a different dose form from the product")
        return None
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
    least = 0 if med.directions.prn else phase.doses_per_day_min * mg[target]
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
