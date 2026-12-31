"""Dose check: can the prescription be read, and is the dose right for this patient?"""

import re
from dataclasses import dataclass
from datetime import timedelta

from core.schemas import Finding, FindingType, Severity
from rules import policy
from rules.amounts import Amounts, Step, amount_text, amounts, counts_units, mg_per_unit
from rules.context import Med, Review, make_finding, unverifiable
from rules.names import classes_of, name_only
from tools import DoseCheck, check_dose
from tools.store import store

ORDER = list(Severity)


@dataclass(frozen=True)
class Problem:
    severity: Severity
    ingredient: str
    text: str
    record_ids: tuple[str, ...] = ()


class Unchecked(Exception):
    """The dose could not be checked, and the reason matters."""


def check(review: Review) -> list[Finding]:
    rx = review.rx
    if not rx.known:
        name = rx.ingredients or (name_only(rx.text),)
        return [
            unverifiable(
                name,
                f'"{rx.text}" could not be matched to a drug in the table, so its dose and most '
                f"safety checks could not be done. {rx.lookup.message}",
                "policy:unreadable-prescription",
            )
        ]
    dose = amounts(rx)
    unclear = list(dose.problems)
    unchecked: list[str] = []
    problems: list[Problem] = []
    adults_only = _adults_only(review)
    if adults_only:
        unchecked.append(
            f"no {' or '.join(adults_only)} limits are recorded for age "
            f"{review.case.patient.age:g}, and adult limits are not used for opioids or "
            "benzodiazepines, so a pharmacist must decide"
        )
    for index, step in enumerate(dose.steps):
        for ingredient in rx.lookup.dose_basis_ingredients:
            if ingredient in adults_only:
                continue
            loading = _short_high_dose(ingredient, step, index == 0 and len(dose.steps) > 1)
            try:
                problem = _check_step(review, ingredient, step, loading)
            except Unchecked as reason:
                unchecked.append(str(reason))
                continue
            if problem:
                problems.append(problem)
    if not problems and (mix_up := _far_too_little(review, dose)):
        problems.append(mix_up)
    jump = _compare_with_current(review, dose)
    if jump and all(ORDER.index(jump.severity) < ORDER.index(p.severity) for p in problems):
        problems.append(jump)

    if rx.lookup.product_status == "not_listed" and not problems and not _sold_by_units(rx):
        unclear.append(f"{rx.lookup.strength_text} is not a listed strength or form of {rx.label}")
    if (
        rx.lookup.product_status == "ambiguous"
        and rx.lookup.release is None
        and policy.SALT_REQUIRED & set(rx.ingredients)
    ):
        unclear.append("the salt or release type is not written, and it changes the product")
    if rx.directions and not _route_fits(review):
        unclear.append(
            f"the directions say {rx.directions.route} use, but this product is {_route(review)}"
        )

    findings = []
    review.dose_flagged = bool(problems)
    if problems:
        problems.sort(key=lambda p: ORDER.index(p.severity))
        findings.append(
            make_finding(
                FindingType.DOSE,
                problems[0].severity,
                [p.ingredient for p in problems],
                " ".join(dict.fromkeys(p.text for p in problems)),
                [r for p in problems for r in p.record_ids],
            )
        )
    records = []
    if unclear:
        records.append("policy:unreadable-prescription")
    if unchecked:
        records.append("policy:unchecked-dose")
    if all(p.severity == policy.MINOR for p in problems) and (
        unknown := _unknown_current_dose(review)
    ):
        unclear.append(unknown)
        records.append("policy:missing-patient-facts")
    if implausible := _implausible_weight(review):
        unclear.append(implausible)
        records.append("policy:missing-patient-facts")
    if unclear or unchecked:
        reasons = "; ".join(dict.fromkeys([*unclear, *unchecked]))
        text = f"The dose of {rx.label} is not certain: {reasons}."
        finding = unverifiable(rx.ingredients, text, *records)
        findings.append(finding)
        if adults_only:
            review.for_pharmacist.append(finding)
    return findings


def _adults_only(review: Review) -> list[str]:
    """Prescribed opioids and benzodiazepines with no row for this minor's age, neither a dose
    limit nor an age contraindication, which rules/contraindications.py reports."""
    age = review.case.patient.age
    if age >= policy.ADULT_AGE:
        return []
    return [
        name
        for name in review.rx.ingredients
        if classes_of(name) & policy.NO_ADULT_LIMITS_CLASSES
        and not _table_covers(name, "age", age)
        and not any(
            row.data["ingredient"] == name
            and (row.data["population"].get("age_min_years") or 0) <= age
            and age < (row.data["population"].get("age_max_years") or policy.ADULT_AGE)
            for row in store().table("dose_limits")
        )
    ]


def _short_high_dose(name: str, step: Step, first_of_several: bool) -> bool:
    """A single dose or short course that is meant to be above the usual range."""
    if name not in policy.SHORT_HIGH_DOSES or name not in step.mg:
        return False
    most_mg, most_days, first_only = policy.SHORT_HIGH_DOSES[name]
    days = 1 if step.one_time else step.days
    short = most_days is None or (days is not None and days <= most_days)
    daily = step.mg[name] * (1 if step.one_time else step.per_day or 1)
    return short and daily <= most_mg * 1.001 and (first_of_several or not first_only)


def _fine_with_normal_kidneys(review: Review, name: str, step: Step) -> bool:
    """A high dose the pharmacist accepts for adults whose recorded kidney function is normal."""
    if name not in policy.ACCEPTED_WITH_NORMAL_KIDNEYS or name not in step.mg:
        return False
    most_single, most_daily, lowest_crcl = policy.ACCEPTED_WITH_NORMAL_KIDNEYS[name]
    single, daily = step.mg[name], step.mg[name] * (step.per_day or 1)
    return (
        review.case.patient.age >= policy.ADULT_AGE
        and review.crcl is not None
        and review.crcl >= lowest_crcl
        and single <= most_single * 1.001
        and daily <= most_daily * 1.001
    )


def _at_least(ratio: float, limit: float) -> bool:
    return ratio >= limit - policy.RATIO_ROUNDING


def _weight_bounds(age: float) -> tuple[float, float]:
    rows = policy.PLAUSIBLE_WEIGHT_KG
    return next(((low, high) for under, low, high in rows if age < under), rows[-1][1:])


def _implausible_weight(review: Review) -> str | None:
    patient = review.case.patient
    low, high = _weight_bounds(patient.age)
    if patient.weight_kg is None or low <= patient.weight_kg <= high:
        return None
    return (
        f"the recorded weight of {patient.weight_kg:g} kg does not fit age {patient.age:g}, so "
        "the age, weight or unit may be wrong"
    )


def _child_ceiling(review: Review, name: str, mg: float, per_day: float) -> float | None:
    """How many times the policy ceiling for a child this daily dose is. A missing or unlikely
    weight is replaced by the heaviest believable one, so the ratio is never overstated."""
    patient = review.case.patient
    ceiling = policy.CHILD_CEILING_MG_PER_KG_PER_DAY.get(name)
    if ceiling is None or patient.age >= policy.TEEN_AGE:
        return None
    low, high = _weight_bounds(patient.age)
    weight = patient.weight_kg
    if weight is None or not low <= weight <= high:
        weight = high
    return mg * per_day / (ceiling * weight)


def _child_overdose(name: str, ratio: float, text: str) -> Problem:
    return Problem(
        _ratio_severity(name, ratio),
        name,
        f"{text}, is {ratio:.2g} times this project's daily ceiling for a child of this size.",
        ("policy:child-dose-ceiling",),
    )


def _far_too_little(review: Review, dose: Amounts) -> Problem | None:
    """ "Give 5 mg" of a liquid that was meant to be 5 mL."""
    rx, patient = review.rx, review.case.patient
    if rx.lookup.unit != "mL" or not rx.directions:
        return None
    if any(phase.units is not None for phase in rx.directions.phases):
        return None
    low, high = _weight_bounds(patient.age)
    weight = patient.weight_kg if patient.weight_kg and low <= patient.weight_kg <= high else low
    for step in dose.steps:
        for name, mg in step.mg.items():
            volume = mg / mg_per_unit(rx)[name] if mg_per_unit(rx).get(name) else None
            useful = policy.CHILD_LOWEST_MG_PER_KG_PER_DOSE.get(name, 0) * weight
            tiny = volume is not None and volume < policy.LIQUID_MIN_ML
            if mg < policy.FAR_BELOW_USEFUL_FRACTION * useful or (
                tiny and patient.age >= policy.LIQUID_MIN_AGE
            ):
                size = f" ({volume:.2g} mL)" if volume else ""
                return Problem(
                    policy.MAJOR,
                    name,
                    f"{amount_text(mg)}{size} of this liquid is far below a useful {name} dose. "
                    "It may have been meant in mL.",
                    ("policy:child-dose-ceiling",),
                )
    return None


def _route(review: Review) -> str:
    return review.rx.route or "oral"


def _route_fits(review: Review) -> bool:
    written, actual = review.rx.directions.route, _route(review)
    into_muscle = written == "injection" and actual == "subcutaneous"
    if into_muscle and policy.INTRAMUSCULAR_OK & set(review.rx.ingredients):
        return True
    return written in (None, actual)


def _sold_by_units(rx: Med) -> bool:
    """The table lists no strengths of this product, or not the usual one, which is in units."""
    row = store().get(rx.lookup.record_ids[0])
    usual = policy.UNIT_STRENGTHS.get(rx.ingredients[0], ())
    return not row.data["products"] or rx.lookup.other_strength in usual


def _check_step(review: Review, name: str, step: Step, loading: bool) -> Problem | None:
    patient, lookup = review.case.patient, review.rx.lookup
    mg, per_day = step.mg.get(name), step.per_day or 1  # no limit: one dose is still checked
    if mg is None:
        return _check_plausible(review, name, step)

    def run(ingredient: str = name, **changes) -> DoseCheck:
        args = dict(
            age=patient.age,
            weight_kg=patient.weight_kg,
            crcl_ml_min=review.crcl,
            route=_route(review),
            form=lookup.form or lookup.release,
        )
        return review.call(check_dose, ingredient, mg, per_day, **(args | changes))

    if mg * per_day <= policy.ACCEPTED_DAILY_MG.get(name, 0):
        review.note("dose", f"{name} {mg * per_day:g} mg a day is within the accepted dose.")
        return None
    if step.one_time and mg <= policy.ACCEPTED_ONE_TIME_MG.get(name, 0):
        review.note("dose", f"{name} {mg:g} mg as one dose is within the accepted one-time dose.")
        return None

    result = run()
    if result.reason == "age_not_covered" and name in policy.SAME_DOSE_AS:
        result = run(policy.SAME_DOSE_AS[name])
        review.note("dose", f"Child {name} dose checked against {result.ingredient} limits.")
    if result.reason in ("age_not_covered", "missing_weight") and patient.age >= policy.TEEN_AGE:
        result = run(age=18, weight_kg=None)
        review.note("dose", f"No {name} limits for age {patient.age:g}; adult limits were used.")
    if result.reason == "missing_weight" and patient.age >= policy.ADULT_AGE:
        light = run(weight_kg=policy.LIGHT_ADULT_KG)
        if light.status in ("within_range", "under_minimum"):
            review.note("dose", f"{name} is within limits even for a light adult.")
            return None
    if result.reason == "route_or_form_not_covered" and lookup.release == "extended":
        return _check_extended_release(review, name, step, run(form="immediate"))

    child = _child_ceiling(review, name, mg, per_day)
    if result.status == "cannot_check":
        if child and child > 1 + policy.STATED_MG_TOLERANCE:
            return _child_overdose(name, child, _dose_text(name, result))
        return _explain_unchecked(review, name, step, result)
    if child and _at_least(child, policy.CRITICAL_RATIO) and result.status != "over_maximum":
        return _child_overdose(name, child, _dose_text(name, result))
    if result.status == "not_recommended":
        if _table_covers(name, "renal", review.crcl):
            return None  # rules/contraindications.py reports it
        return Problem(policy.MAJOR, name, f"{name}: {result.message}", tuple(result.record_ids))
    if result.status == "over_maximum":
        return _over_maximum(review, name, step, result)
    if result.status == "under_minimum":
        return _under_minimum(review, name, step, result)
    return _within_range(review, name, step, result, loading)


def _table_covers(name: str, kind: str, value: float | None) -> bool:
    """A contraindication row of this kind already applies at this age or kidney function."""
    key = {"renal": "crcl_below", "age": "age_below"}[kind]
    return value is not None and any(
        name in row.ingredients and row.data["kind"] == kind and value < row.data["criterion"][key]
        for row in store().table("contraindications")
    )


def _dose_text(name: str, result: DoseCheck) -> str:
    return (
        f"{name} {amount_text(result.dose_mg)} per dose, "
        f"up to {amount_text(result.daily_dose_mg)} a day"
    )


def _used_to(review: Review, name: str, new_daily_mg: float) -> bool:
    """The patient already takes nearly this much. An unknown current dose does not count,
    unless it is the same tablet, which is then a refill."""
    if not review.established:
        return False
    current = _current_daily_mg(review, name)
    if current is None:
        strength = review.rx.lookup.stated_mg
        return any(
            review.same_drug(m) and m.directions is None and m.lookup.stated_mg == strength
            for m in review.current
        )
    return new_daily_mg <= current * policy.ESTABLISHED_DOSE_RATIO


def _explain_unchecked(review: Review, name: str, step: Step, result: DoseCheck) -> Problem | None:
    if result.reason == "no_labeled_maximum":
        ratio = result.ratio_to_usual or 0
        limit = policy.NO_MAXIMUM_CRITICAL_RATIO
        if _used_to(review, name, result.daily_dose_mg):
            limit = policy.NO_MAXIMUM_CRITICAL_RATIO_ESTABLISHED
            if ratio < limit:
                review.note("dose", f"{result.message} The patient already takes {name}.")
                return None
        return Problem(
            policy.CRITICAL if ratio >= limit else policy.MAJOR,
            name,
            f"{_dose_text(name, result)}, is {ratio:g} times the usual dose. The label gives no "
            "maximum, so this needs confirmation.",
            tuple(result.record_ids),
        )
    if result.reason == "age_not_covered" and _table_covers(name, "age", review.case.patient.age):
        review.note("dose", f"{name}: {result.message} See the age contraindication.")
        return None
    key = (name, _route(review))
    if key in policy.PLAUSIBLE_CEILINGS and result.reason in (
        "ingredient_not_in_table",
        "route_or_form_not_covered",
    ):
        return _check_plausible(review, name, step)
    raise Unchecked(result.message.rstrip("."))


def _check_plausible(review: Review, name: str, step: Step) -> Problem | None:
    """No labeled limit: compare the dose with this project's ceiling for a gross error."""
    ceilings = policy.PLAUSIBLE_CEILINGS.get((name, _route(review)), {})
    doses = step.other | ({"mg": step.mg[name]} if name in step.mg else {})
    kind = next((k for k in ceilings if k in doses), None)
    if kind is None:
        raise Unchecked(f"no dose limits are recorded for this form of {name}")
    if review.case.patient.age < policy.TEEN_AGE:
        raise Unchecked(f"no {name} limits are recorded for age {review.case.patient.age:g}")
    single, daily = ceilings[kind]
    if name in policy.NEW_INSULIN_CEILING and not review.established:
        single, daily = policy.NEW_INSULIN_CEILING[name]
    dose, per_day = doses[kind], step.per_day or 1
    ratio = max(dose / single, dose * per_day / daily)
    unit = {"each": "unit(s) of the product"}.get(kind, kind)
    text = f"{name} {dose:g} {unit} per dose, {round(dose * per_day, 2):g} a day"
    if ratio <= 1 + policy.STATED_MG_TOLERANCE:
        review.note("dose", f"{text}: no labeled limit is recorded; it is a plausible dose.")
        return None
    text = f"{text}, is {ratio:.2g} times the highest dose this project treats as plausible"
    if name not in policy.DANGEROUS_WITHOUT_LIMIT:
        raise Unchecked(text)
    return Problem(
        _ratio_severity(name, ratio),
        name,
        f"{text}. The label gives no limit, so this needs confirmation.",
        ("policy:unchecked-dose",),
    )


def _check_extended_release(
    review: Review, name: str, step: Step, result: DoseCheck
) -> Problem | None:
    """No limits for the long-acting form: compare the daily total with immediate release."""
    limit = policy.EXTENDED_RELEASE_MAX_DAILY_MG.get(name) or result.max_daily_mg
    if limit:
        ratio = result.daily_dose_mg / limit
    elif result.ratio_to_usual:
        ratio = result.ratio_to_usual
    else:
        raise Unchecked(f"no dose limits are recorded for long-acting {name}")
    text = f"long-acting {_dose_text(name, result)}, is {ratio:.2g} times the comparison limit"
    if ratio >= policy.EXTENDED_RELEASE_PROBLEM_RATIO:
        return Problem(_ratio_severity(name, ratio), name, f"{text}.", tuple(result.record_ids))
    once_a_day = step.daily_units is not None and step.daily_units <= 1
    if ratio > 1 and not once_a_day and not _used_to(review, name, result.daily_dose_mg):
        raise Unchecked(f"{text}, and this form has no limits of its own")
    review.note(
        "dose", f"Long-acting {name} has no limits of its own; compared with immediate release."
    )
    return None


def _ratio_severity(name: str, ratio: float) -> Severity:
    high_alert = name in policy.HIGH_ALERT_DRUGS and ratio > policy.CRITICAL_RATIO_HIGH_ALERT
    critical = high_alert or _at_least(ratio, policy.CRITICAL_RATIO)
    return policy.CRITICAL if critical else policy.MAJOR


def _over_maximum(review: Review, name: str, step: Step, result: DoseCheck) -> Problem | None:
    patient, ids = review.case.patient, tuple(result.record_ids)
    text = _dose_text(name, result)
    ratio = result.ratio_to_max or 0

    per_kg = policy.CHILD_MG_PER_KG_PER_DOSE.get(name)
    if per_kg and patient.weight_kg and patient.age < policy.TEEN_AGE:
        allowed = per_kg * patient.weight_kg * (1 + policy.STATED_MG_TOLERANCE)
        if result.dose_mg <= allowed:
            if "frequency" not in result.exceeded:
                review.note(
                    "dose", f"{text}, is above the package chart but within {per_kg} mg/kg."
                )
                return None
            ratio = (step.per_day or 1) / (result.max_doses_per_day or 1)
            result = result.model_copy(update={"exceeded": ["frequency"]})

    soft = policy.KIDNEY_SOFT_LIMIT.get(name)
    if soft is not None and review.crcl is not None and review.crcl >= soft:
        normal = review.call(check_dose, name, result.dose_mg, step.per_day or 1, patient.age)
        if normal.status != "over_maximum":
            return Problem(
                policy.MINOR, name, f"{text}, is above the labeled limit for this CrCl.", ids
            )

    frequency_only = result.exceeded == ["frequency"]
    if step.prn and "single_dose" not in result.exceeded and ratio <= policy.PRN_DAILY_RATIO:
        limit = (
            f"{result.max_doses_per_day:g} doses"
            if frequency_only
            else f"{result.max_daily_mg:g} mg"
        )
        review.counsel(f"Do not take more than {limit} of {name} in one day.")
        return Problem(
            policy.MINOR,
            name,
            f"Taken as often as allowed, {text}, exceeds the daily limit of {limit}.",
            ids,
        )
    weekly = (result.max_doses_per_day or 1) < 1  # a weekly drug taken daily is never minor
    if frequency_only and result.max_daily_mg and not weekly:
        return Problem(
            policy.FREQUENCY_ONLY_SEVERITY,
            name,
            f"{name} is written more often than the labeled {result.max_doses_per_day:g} time(s) "
            "a day, though the daily total is within limits.",
            ids,
        )
    parts = ", ".join(result.exceeded).replace("_", " ")
    return Problem(
        _ratio_severity(name, ratio),
        name,
        f"{text}, is {ratio:.3g} times the maximum ({parts}).",
        ids,
    )


def _under_minimum(review: Review, name: str, step: Step, result: DoseCheck) -> Problem | None:
    strength = mg_per_unit(review.rx).get(name)
    fraction = result.daily_dose_mg / result.min_daily_mg
    if (
        step.one_time
        or step.prn
        or (step.per_day or 1) < 1
        or strength in policy.LOW_DOSE_PRODUCTS.get(name, ())
        or fraction >= policy.UNDER_MINIMUM_FRACTION
    ):
        review.note("dose", f"{result.message} Not flagged for this schedule or product.")
        return None
    return Problem(
        policy.UNDER_MINIMUM_SEVERITY,
        name,
        f"{_dose_text(name, result)}, is below the lowest effective dose of "
        f"{result.min_daily_mg:g} mg a day.",
        tuple(result.record_ids),
    )


def _within_range(
    review: Review, name: str, step: Step, result: DoseCheck, loading: bool
) -> Problem | None:
    ids = tuple(result.record_ids)
    text = _dose_text(name, result)
    fewest = policy.MINIMUM_DOSES_PER_DAY.get(name)
    if fewest and (step.per_day or 0) < fewest and not step.one_time:
        return Problem(
            policy.MAJOR, name, f"{name} is written less often than {fewest} times a day.", ids
        )
    names = (review.rx.lookup.product_name or "") + review.rx.text.lower()
    if name == "nitrofurantoin" and re.search("macrobid|monohydrate", names.lower()):
        if result.daily_dose_mg > policy.MACROBID_MAX_DAILY_MG:
            return Problem(policy.MAJOR, name, f"{text}, but Macrobid is given twice daily.", ids)
    if result.above_usual_range:
        ratio = result.ratio_to_usual
        high = _at_least(ratio, policy.ABOVE_USUAL_RATIO) or (
            name in policy.HIGH_ALERT_DRUGS and ratio > policy.ABOVE_USUAL_RATIO_HIGH_ALERT
        )
        accepted = (
            loading
            or _used_to(review, name, result.daily_dose_mg)
            or _fine_with_normal_kidneys(review, name, step)
        )
        if high and not accepted and name not in policy.ABOVE_USUAL_ACCEPTED:
            return Problem(
                policy.ABOVE_USUAL_SEVERITY,
                name,
                f"{text}, is {result.ratio_to_usual:g} times the usual dose, though under the "
                "highest labeled dose. Confirm it is intended.",
                ids,
            )
        review.note("dose", f"{text}, is above the usual range but within the maximum.")
    for gap in result.unchecked:
        if "kidney" not in gap:  # rules/contraindications.py weighs missing kidney function
            review.note("dose", f"{name}: {gap}.")
    return None


def _compare_with_current(review: Review, dose: Amounts) -> Problem | None:
    """A large jump from the patient's own dose may be a decimal error under the maximum."""
    if len(dose.steps) != 1 or dose.steps[0].one_time:
        return None
    for name in review.rx.lookup.dose_basis_ingredients:
        new, old, unit = dose.daily_mg(name), _current_daily_mg(review, name), "mg"
        if not new and dose.steps[0].daily_other():
            unit, new = dose.steps[0].daily_other()
            old = _current_daily_other(review, unit)
        if not new or not old:
            continue
        if dose.steps[0].prn and new < old or _short_high_dose(name, dose.steps[0], False):
            continue
        ratio = max(new / old, old / new)
        if ratio >= policy.DOSE_JUMP_RATIO:
            word = "times" if new > old else "times below"
            critical = new > old and ratio >= policy.DOSE_JUMP_CRITICAL_RATIO
            return Problem(
                policy.CRITICAL if critical else policy.MAJOR,
                name,
                f"{name} {_amount(new, unit)} a day is {ratio:.3g} {word} the patient's current "
                f"{_amount(old, unit)} a day. Possible decimal or strength error.",
                ("policy:dose-change",),
            )
    return None


def _amount(value: float, unit: str) -> str:
    return amount_text(value) if unit == "mg" else f"{value:g} {unit}"


def _current_daily_other(review: Review, unit: str) -> float | None:
    for med in review.current:
        if review.same_drug(med):
            for step in amounts(med).steps:
                if (daily := step.daily_other()) and daily[0] == unit:
                    return daily[1]
    return None


def _unknown_current_dose(review: Review) -> str | None:
    """The patient already takes the drug, but how much is not known."""
    for name in review.rx.ingredients:
        if name not in policy.CURRENT_DOSE_REQUIRED or _current_daily_mg(review, name):
            continue
        if entries := [med.text for med in review.current if name in med.ingredients]:
            review.stopped_for.update(entries)  # one finding about these entries is enough
            return (
                f"the patient already takes {name} ({', '.join(dict.fromkeys(entries))}), but the "
                "current daily dose cannot be worked out and needs confirming"
            )
    return None


def _current_daily_mg(review: Review, name: str) -> float | None:
    for med in review.current:
        if review.same_drug(med) and med.directions and med.route in (None, _route(review)):
            if daily := amounts(med).daily_mg(name):
                return daily
    recent = [
        (fill.date_filled, mg_per_unit(med)[name] * fill.quantity / fill.days_supply)
        for med, fill in review.fills
        if review.same_drug(med)
        and name in mg_per_unit(med)
        and counts_units(med)
        and med.route in (None, _route(review))
        and fill.date_filled >= review.case.as_of - timedelta(days=180)
    ]
    return max(recent)[1] if recent else None
