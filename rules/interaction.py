"""Interactions between the prescribed drug and everything the patient takes now."""

from core.schemas import Finding, FindingType, Severity
from rules import policy
from rules.amounts import amounts
from rules.context import Med, Review, is_known, make_finding, unverifiable
from rules.duplication import class_duplicate
from rules.names import classes_of, drug_classes, low_risk, name_only
from tools import Interaction, check_interactions
from tools.store import store

ORDER = list(Severity)


def check(review: Review) -> list[Finding]:
    rx = review.rx
    findings: list[Finding] = []
    for med in review.current:
        if rx.ingredients and set(med.ingredients) == set(rx.ingredients):
            continue  # the same drug: see refills and duplication
        if not rx.ingredients or not med.ingredients:
            continue
        result = review.call(check_interactions, list(rx.ingredients), list(med.ingredients))
        hits = [hit for hit in result.interactions]
        if not is_known(rx.ingredients) or not is_known(med.ingredients):
            found = {hit.record_id for hit in hits}
            hits += [hit for hit in _by_class(rx, med) if hit.record_id not in found]
        worst = _worst(review, med, hits)
        if worst is None:
            continue
        if class_duplicate(review, med):
            continue  # two drugs of one class: rules/duplication.py reports it once
        if worst.severity != policy.MINOR:
            review.stopped_for.add(med.text)
        findings.append(worst)
    return findings


def _worst(review: Review, med: Med, hits: list[Interaction]) -> Finding | None:
    """One finding per interacting medicine, at its most severe."""
    judged = [(s, hit) for hit in hits if (s := _severity(review, med, hit)) is not None]
    for hit in hits:
        if hit not in [h for _, h in judged]:
            review.note("interaction", f"{' + '.join(hit.pair)}: not a concern at this dose.")
            review.counsel(f"{' with '.join(hit.pair)}: {hit.effect}")
    if not judged:
        return None
    severity, hit = min(judged, key=lambda pair: ORDER.index(pair[0]))
    mine = [i for i in review.rx.ingredients if i in hit.pair] or list(review.rx.ingredients)
    theirs = [i for i in med.ingredients if i in hit.pair] or list(med.ingredients)
    if severity == policy.MINOR:
        review.counsel(f"{' with '.join(hit.pair)}: {hit.effect}")
    named = {*mine, *theirs}
    exact = [h.record_id for s, h in judged if s == severity and set(h.pair) <= named]
    return make_finding(
        FindingType.INTERACTION,
        severity,
        [*mine, *theirs],
        f"{' + '.join(mine)} with {' + '.join(theirs)} ({med.source}): {hit.effect} "
        f"{hit.management}",
        exact or ["policy:class-interaction"],  # a row about a relative is not cited
    )


def _severity(review: Review, med: Med, hit: Interaction) -> Severity | None:
    """The table's severity, adjusted by the reviewed exceptions in policy.py."""
    pair = frozenset(hit.pair)
    if pair in policy.DOSE_DEPENDENT_PAIRS:
        name, limit = policy.DOSE_DEPENDENT_PAIRS[pair]
        source = review.rx if name in review.rx.ingredients else med
        daily = amounts(source).daily_mg(name)
        if daily is None:  # directions missing: assume one unit a day of the listed strength
            daily = source.lookup.amount_mg_per_unit.get(name)
        if daily is not None and daily <= limit:
            return None
    if "fluconazole" in pair and "fluconazole" in review.rx.ingredients:
        other = next(iter(pair - {"fluconazole"}))
        if review.rx.directions and review.rx.directions.one_time:
            return policy.SINGLE_DOSE_FLUCONAZOLE.get(other, hit.severity)
    if pair in policy.SOFTENED_PAIRS:
        return policy.SOFTENED_PAIRS[pair]
    local = any(m.route in policy.LOW_ABSORPTION_ROUTES for m in (review.rx, med))
    if hit.severity == policy.MAJOR and (local or _intended(review, pair)):
        return policy.MINOR
    return hit.severity


def _intended(review: Review, pair: frozenset[str]) -> bool:
    """A major pair that is often prescribed on purpose, with nothing against it on the profile."""
    if pair in policy.POTASSIUM_PAIRS and (
        review.kidney_disease
        or (review.crcl is not None and review.crcl < policy.POTASSIUM_PAIR_MIN_CRCL)
        or review.condition_matching(policy.POTASSIUM_CONCERN)
    ):
        return False
    if pair in policy.HEART_FAILURE_PAIRS and review.condition_matching("heart failure|chf"):
        return True
    if pair in policy.QT_PAIRS and review.condition_matching(policy.QT_CONCERN):
        return False
    usual = policy.OFTEN_INTENDED_PAIRS | policy.POTASSIUM_PAIRS | policy.QT_PAIRS
    return pair in usual and review.established


def _by_class(a: Med, b: Med) -> list[Interaction]:
    """Interactions the labels state for a whole class, for medicines outside the table. For
    example lorazepam with oxycodone, from the benzodiazepine and opioid boxed warnings."""

    def stand_ins(med: Med) -> set[str]:
        names = set(med.ingredients)
        for ingredient in med.ingredients:
            if not is_known([ingredient]):
                for group in classes_of(ingredient) & set(policy.CLASS_WIDE_INTERACTIONS):
                    names |= drug_classes()[group]
        return names

    left, right = stand_ins(a), stand_ins(b)
    for one, other, names in ((a, b, left), (b, a, right)):
        for group, partner in policy.CLASS_PAIR_INTERACTIONS.items():
            outside = {i for i in one.ingredients if not is_known([i])}
            if outside & drug_classes()[group] and set(other.ingredients) & drug_classes()[partner]:
                names |= drug_classes()[group]
    fields = ("pair", "severity", "effect", "management", "review_note")
    return [
        Interaction(record_id=row.id, **{f: row.data.get(f) for f in fields})
        for row in store().table("interactions")
        for x, y in [row.data["pair"]]
        if (x in left and y in right) or (y in left and x in right)
    ]


def check_unlisted(review: Review) -> list[Finding]:
    """Current medicines whose interactions could not be fully checked. This runs last, because a
    medicine that already has a serious finding of its own is not reported a second time."""
    unread, outside = [], []
    for med in review.current:
        if review.same_drug(med) and not med.leftover:
            continue  # the prescribed drug itself, which rules/dose.py has read
        if med.ingredients and is_known(med.ingredients) and not med.leftover:
            continue
        if not med.ingredients and low_risk(med.text, review.rx.ingredients):
            review.note("interaction", f"{med.text} is not in the tables; treated as low risk.")
            continue
        if med.text in review.stopped_for:
            review.note("interaction", f"{med.text} was only partly checked for interactions.")
            continue
        (unread if med.leftover or not med.ingredients else outside).append(med)
    if not unread and not outside:
        return []
    names = [n for med in outside for n in med.ingredients if not is_known([n])]
    names += [n for med in unread for n in med.ingredients or (name_only(med.text),)]
    reasons = []
    if outside:
        listed = ", ".join(med.text for med in outside)
        reasons.append(f"not in the tables: {listed}")
    if unread:
        listed = ", ".join(med.text for med in unread)
        reasons.append(f"not recognized, or only in part, and possibly misspelled: {listed}")
    return [
        unverifiable(
            [*review.rx.ingredients, *names],
            f"Interactions with {review.rx.label} could not be checked for these current "
            f"medicines ({'; '.join(reasons)}).",
            "policy:unchecked-current-medicine",
        )
    ]
