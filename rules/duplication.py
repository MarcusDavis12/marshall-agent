"""Duplicate therapy: the same ingredient twice, or two drugs of one class."""

from collections.abc import Iterable

from core.schemas import Finding, FindingType, Severity
from rules import policy
from rules.amounts import amounts
from rules.context import Med, Review, is_known, make_finding
from rules.names import classes_of
from tools import check_dose, check_interactions
from tools.drugs import RELEASE_WORDS


def check(review: Review) -> list[Finding]:
    findings: list[Finding] = []
    for med in review.current:
        if finding := _compare(review, med):
            findings.append(finding)
            review.stopped_for.add(med.text)
    findings += _totals(review, has_class_finding=bool(findings))
    review.audit.record(
        review.case.id,
        "check_duplication",
        compared=[m.text for m in review.current],
        findings=[f.model_dump(mode="json") for f in findings],
    )
    return findings


def _compare(review: Review, med: Med) -> Finding | None:
    """A different release form of the same drug, or another drug of the same class."""
    rx = review.rx
    if rx.ingredients and set(rx.ingredients) == set(med.ingredients):
        return _same_drug(review, med)
    if set(rx.ingredients) & set(med.ingredients) - {"acetaminophen"}:
        return None  # a shared ingredient: see _totals
    if group := class_duplicate(review, med):
        return _finding(
            review,
            [med],
            _class_severity(rx, med),
            [*rx.ingredients, *med.ingredients],
            f"{rx.label} and {med.label} ({med.source}) are both {group}.",
        )
    return None


def _finding(
    review: Review, meds: list[Med], severity: Severity, ingredients: list[str], text: str
) -> Finding:
    records = [r for med in meds for r in med.lookup.record_ids]
    return make_finding(
        FindingType.DUPLICATION,
        severity,
        ingredients,
        text,
        [*review.rx.lookup.record_ids, *records],
    )


def _same_drug(review: Review, med: Med) -> Finding | None:
    """Usually the refill or dose change of a medicine the patient already takes, under either
    its brand or generic name. Taking it too early is for rules/refills.py to report."""
    rx = review.rx
    if _long_with_short(rx, med, rx.ingredients):
        review.note("duplication", f"Long- and short-acting {rx.label} are often combined.")
        return None
    if not _releases_differ(rx, med):
        return None
    return _finding(
        review,
        [med],
        policy.DUPLICATION_SEVERITY,
        list(rx.ingredients),
        f"The patient already takes {rx.label} in a different release form. Confirm this "
        "replaces it.",
    )


def _releases_differ(a: Med, b: Med) -> bool:
    releases = {_release(a), _release(b)}
    return "extended" in releases and None not in releases and len(releases) > 1


def _release(med: Med) -> str | None:
    words = med.text.lower().split()
    if set(words) & set(policy.RELEASE_NOT_IMPLIED_BY_BRAND) and not set(words) & {*RELEASE_WORDS}:
        return None
    return med.lookup.release


def _long_with_short(a: Med, b: Med, shared: Iterable[str]) -> bool:
    return _releases_differ(a, b) and set(shared) <= policy.LONG_AND_SHORT_ACTING_OK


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


def _replaced(review: Review) -> Med | None:
    """The current product that this prescription continues: the same drug, preferably in the
    same strength. An over-the-counter strength is not assumed to be replaced by another one."""
    rx = review.rx
    same = [m for m in review.current if m.ingredients and review.same_drug(m)]
    strength = rx.lookup.stated_mg

    def added(med: Med) -> bool:
        otc = policy.OTC_STRENGTHS_MG.get(rx.ingredients[0], ()) if rx.ingredients else ()
        return med.lookup.stated_mg != strength and any(v in otc for v in med.lookup.stated_mg)

    same = [m for m in same if not added(m)]
    return next((m for m in same if m.lookup.stated_mg == strength), same[0] if same else None)


def _totals(review: Review, has_class_finding: bool) -> list[Finding]:
    """Add up each prescribed ingredient over the prescription and every current product."""
    rx, replaced = review.rx, _replaced(review)
    if replaced:
        review.note(
            "duplication",
            f"{rx.label} is already on the profile; read as a refill or dose change, not a "
            "second supply.",
        )
    findings: list[Finding] = []
    for name in rx.ingredients:
        others = [m for m in review.current if m is not replaced and name in m.ingredients]
        others = [m for m in others if m.text not in review.stopped_for or _products_differ(rx, m)]
        others = [m for m in others if not _long_with_short(rx, m, [name])]
        if others and (found := _total(review, name, others, has_class_finding)):
            findings.append(found)
    return _one_per_product(findings)


def _products_differ(a: Med, b: Med) -> bool:
    return set(a.ingredients) != set(b.ingredients)


def _one_per_product(findings: list[Finding]) -> list[Finding]:
    """Two combination products can share two ingredients. That is one problem."""
    if len(findings) < 2:
        return findings
    findings.sort(key=lambda f: list(Severity).index(f.severity))
    names = list(dict.fromkeys(i for f in findings for i in f.ingredients))
    text = " ".join(f.description for f in findings)
    return [findings[0].model_copy(update={"ingredients": names, "description": text})]


def _total(review: Review, name: str, others: list[Med], quiet: bool) -> Finding | None:
    rx = review.rx
    same_drug = all(review.same_drug(m) for m in others)
    products = ", ".join(m.text for m in others)
    text = f"{rx.label} and the patient's current {products} all contain {name}"
    parts = [amounts(m).daily_mg(name) for m in (rx, *others)]
    total = sum(p for p in parts if p)
    result = None
    if total:
        result = review.call(
            check_dose, name, total / 24, 24, review.case.patient.age, review.case.patient.weight_kg
        )
    over = result is not None and result.status == "over_maximum"
    if over and result.exceeded == ["frequency"]:
        over = False
    limit = check_dose(name, 1, 1, review.case.patient.age).max_daily_mg
    severity = policy.DUPLICATION_SEVERITY
    if over:
        at_least = "" if None not in parts else "at least "
        text += f": {at_least}{total:g} mg a day together, above the maximum"
    elif None in parts:
        text += ", and the total daily amount cannot be verified because directions are missing"
    elif limit is None and name == "acetaminophen":
        text += f": {total:g} mg a day together, which cannot be compared with a limit"
    else:
        text += f": up to {total:g} mg a day together"
        if same_drug:  # two strengths of one drug, taken together within the limit
            review.note("duplication", f"{text}.")
            return None
        if name == "acetaminophen":
            severity = policy.SHARED_INGREDIENT_WITHIN_LIMIT_SEVERITY
            review.counsel(f"Do not take more than {limit:g} mg of {name} a day from all products.")
    if quiet and not over:
        review.note("duplication", f"{text}.")
        return None
    if severity != policy.SHARED_INGREDIENT_WITHIN_LIMIT_SEVERITY:
        review.stopped_for.update(m.text for m in others)
    return _finding(review, others, severity, [name], f"{text}.")
