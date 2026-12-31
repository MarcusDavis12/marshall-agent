"""Duplicate therapy: the same ingredient twice, or two drugs of one class."""

import re
from collections.abc import Iterable

from core.schemas import Finding, FindingType, Severity
from rules import policy
from rules.amounts import amounts
from rules.context import Med, Review, classes_of, is_known, make_finding
from tools import calc_refill_timing, check_dose, check_interactions
from tools.store import store


def check(review: Review) -> list[Finding]:
    found = [_compare(review, med) for med in review.current]
    findings = [f for f in found if f]
    review.audit.record(
        review.case.id,
        "check_duplication",
        compared=[m.text for m in review.current],
        findings=[f.model_dump(mode="json") for f in findings],
    )
    return findings


def _compare(review: Review, med: Med) -> Finding | None:
    rx = review.rx
    shared = sorted(set(rx.ingredients) & set(med.ingredients))
    if shared and set(rx.ingredients) == set(med.ingredients):
        return _same_drug(review, med)
    if other := [i for i in shared if i != "acetaminophen"]:
        if _long_with_short(rx, med, other):
            review.note("duplication", f"Long- and short-acting {other[0]} are often combined.")
            return None
        return _shared_ingredient(review, med, other)
    if group := class_duplicate(review, med):
        return _finding(
            review,
            med,
            _class_severity(rx, med),
            [*rx.ingredients, *med.ingredients],
            f"{rx.label} and {med.label} ({med.source}) are both {group}.",
        )
    if shared:
        return _shared_ingredient(review, med, shared)
    return None


def _finding(
    review: Review, med: Med, severity: Severity, ingredients: list[str], text: str
) -> Finding:
    return make_finding(
        FindingType.DUPLICATION,
        severity,
        ingredients,
        text,
        [*review.rx.lookup.record_ids, *med.lookup.record_ids],
    )


def _same_drug(review: Review, med: Med) -> Finding | None:
    """Usually this is the refill or dose change of a medicine the patient already takes."""
    rx = review.rx
    if _long_with_short(rx, med, rx.ingredients):
        review.note("duplication", f"Long- and short-acting {rx.label} are often combined.")
        return None
    if _releases_differ(rx, med):
        reason = "in a different release form"
    elif other_name(rx, med) and not _refill_is_due(review):
        reason = f"under another name ({med.text})"
    else:
        review.note(
            "duplication",
            f"{rx.label} is already on the profile; read as a refill or dose change, not a "
            "second supply.",
        )
        return None
    return _finding(
        review,
        med,
        policy.DUPLICATION_SEVERITY,
        list(rx.ingredients),
        f"The patient already takes {rx.label} {reason}. Confirm this replaces it.",
    )


def _releases_differ(a: Med, b: Med) -> bool:
    releases = {a.lookup.release, b.lookup.release}
    return "extended" in releases and None not in releases and len(releases) > 1


def _long_with_short(a: Med, b: Med, shared: Iterable[str]) -> bool:
    return _releases_differ(a, b) and set(shared) <= policy.LONG_AND_SHORT_ACTING_OK


def _refill_is_due(review: Review) -> bool:
    """The supply on record has nearly run out, so this is a refill under another name."""
    timings = [
        calc_refill_timing(f.date_filled, f.days_supply, review.case.as_of, False).status
        for med, f in review.fills
        if review.same_drug(med)
    ]
    return bool(timings) and all(t == "allowed" for t in timings)


def other_name(a: Med, b: Med) -> bool:
    """One is written by brand and the other is not, or by a different brand."""
    return _brand(a) != _brand(b)


def _brand(med: Med) -> str | None:
    """The brand name written, if any."""
    row = store().get(med.lookup.record_ids[0]) if med.lookup.record_ids else None
    names = row.data["brand_names"] if row else []
    return next((b for b in names if re.search(rf"(?i)\b{re.escape(b)}\b", med.text)), None)


def class_duplicate(review: Review, med: Med) -> str | None:
    """The class both drugs belong to, if taking both is a duplication."""
    rx = review.rx
    if set(rx.ingredients) == set(med.ingredients):
        return None
    if is_known(rx.ingredients) and is_known(med.ingredients) and rx.known and med.known:
        both = set(rx.lookup.therapeutic_classes) & set(med.lookup.therapeutic_classes)
        names = {f"{c.lower()}s" for c in both}
    else:
        ours = {g for i in rx.ingredients for g in classes_of(i)}
        names = {g for i in med.ingredients for g in classes_of(i)} & ours
    if names and _low_dose_aspirin(rx, med):
        review.note("duplication", "Low-dose aspirin was not counted as a second NSAID.")
        return None
    return min(names, default=None)


def _low_dose_aspirin(rx: Med, med: Med) -> bool:
    for one in (rx, med):
        if one.ingredients == ("aspirin",):
            daily = amounts(one).daily_mg("aspirin") or one.lookup.amount_mg_per_unit.get("aspirin")
            return daily is not None and daily <= policy.LOW_DOSE_ASPIRIN_MG
    return False


def _class_severity(rx: Med, med: Med) -> Severity:
    """Two opioids or two SSRIs are also a critical pair in the interaction table."""
    pairs = check_interactions(list(rx.ingredients), list(med.ingredients)).interactions
    opioids = all(any("opioids" in classes_of(i) for i in m.ingredients) for m in (rx, med))
    if opioids or any(hit.severity == policy.CRITICAL for hit in pairs):
        return policy.CRITICAL
    return policy.DUPLICATION_SEVERITY


def _shared_ingredient(review: Review, med: Med, shared: list[str]) -> Finding | None:
    """Two products with one ingredient in common, such as Norco and Tylenol."""
    rx = review.rx
    name = shared[0]
    text = f"{rx.label} and {med.label} ({med.source}) both contain {name}"
    if name != "acetaminophen":
        return _finding(review, med, policy.DUPLICATION_SEVERITY, shared, f"{text}.")
    ours, theirs = amounts(rx).daily_mg(name), amounts(med).daily_mg(name)
    if ours and theirs:
        total = ours + theirs
        result = review.call(check_dose, name, total / 24, 24, review.case.patient.age)
        if result.status == "over_maximum":
            return _finding(
                review,
                med,
                policy.DUPLICATION_SEVERITY,
                shared,
                f"{text}: up to {total:g} mg a day together, above the {result.max_daily_mg:g} mg "
                "maximum.",
            )
        text += f", up to {total:g} mg a day together"
    limit = check_dose(name, 1, 1, review.case.patient.age).max_daily_mg
    if limit:
        review.counsel(f"Do not take more than {limit:g} mg of {name} a day from all products.")
    return _finding(review, med, policy.SHARED_INGREDIENT_WITHIN_LIMIT_SEVERITY, shared, f"{text}.")
