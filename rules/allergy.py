"""Allergy check: same drug, same class, and cross-reactivity between classes."""

import re
from dataclasses import dataclass

from core.schemas import Allergy, Finding, FindingType, Severity
from rules import policy
from rules.context import (
    Review,
    classes_of,
    drug_classes,
    make_finding,
    resolve,
    unverifiable,
    with_generic_names,
    word_in,
)
from tools.store import store

ORDER = list(Severity)


@dataclass(frozen=True)
class Match:
    relation: str  # a key of policy.ALLERGY_SEVERITY
    ingredient: str
    allergy_class: str | None
    record_ids: tuple[str, ...]


def check(review: Review) -> list[Finding]:
    findings: dict[tuple[str, ...], Finding] = {}
    for allergy in review.case.patient.allergies:
        found = _check_one(review, allergy)
        review.audit.record(
            review.case.id,
            "check_allergy",
            substance=allergy.substance,
            finding=found.model_dump(mode="json") if found else None,
        )
        if found is None:
            continue
        # "penicillin" and "amoxicillin" both listed is one problem. Keep the more severe.
        key = (found.type, *found.ingredients)
        if key not in findings or _rank(found) < _rank(findings[key]):
            findings[key] = found
    return list(findings.values())


def _rank(finding: Finding) -> int:
    return ORDER.index(finding.severity)


def _check_one(review: Review, allergy: Allergy) -> Finding | None:
    substance = with_generic_names(allergy.substance.lower())
    if any(re.search(rf"\b{re.escape(p)}", substance) for p in policy.NO_ALLERGY):
        return None
    lookup, _ = resolve(allergy.substance)
    drugs = set(lookup.ingredients)
    groups = {
        row.id.split(":")[1]
        for row in _rows("membership")
        if word_in([*row.data["aliases"], *row.data["members"]], substance)
    }
    drugs |= {m for g in groups for m in drug_classes()[g] if word_in([m], substance)}
    groups |= {g for d in drugs for g in classes_of(d) if g not in policy.EXTRA_CLASSES}
    if lookup.status == "resolved" and not drugs & {*review.rx.ingredients} and len(drugs) > 1:
        # A combination product: which part caused the reaction is unknown, so all are considered.
        review.note("allergy", f"Allergy to {allergy.substance}: every ingredient was considered.")

    if not drugs and not groups:
        return _unknown_allergy(review, allergy, substance)
    match = _best_match(review, drugs, groups)
    if match is None:
        return None
    grade = _grade(allergy.reaction, match)
    severity = policy.ALLERGY_SEVERITY[match.relation][grade]
    if grade == "intolerance" and match.allergy_class == "ace-inhibitors":
        if "cough" in (allergy.reaction or "").lower():
            severity = policy.ACE_COUGH_SEVERITY
    cross = match.relation in ("strong", "moderate", "weak")
    reaction = allergy.reaction or "reaction not recorded"
    if cross and review.established:
        review.note("allergy", f"Already takes {review.rx.label} despite {substance} allergy.")
        return None
    if cross and _tolerated(review, allergy, match):
        review.note("allergy", f"The profile says {match.ingredient} was tolerated.")
        return None
    if severity is None:
        review.note(
            "allergy",
            f"Recorded {allergy.substance} reaction ({reaction}) was not treated as an allergy "
            f"to {match.ingredient}.",
        )
        return None
    how = {
        "same_drug": "is the drug the patient reacted to",
        "same_class": "is in the same drug class",
    }.get(match.relation, "can cross-react")
    return make_finding(
        FindingType.ALLERGY,
        severity,
        [match.ingredient],
        f"Allergy to {allergy.substance} ({reaction}): {match.ingredient} {how}.",
        match.record_ids,
    )


def _rows(kind: str):
    return [r for r in store().table("allergy_classes") if r.data["kind"] == kind]


def _best_match(review: Review, drugs: set[str], groups: set[str]) -> Match | None:
    """The closest relation between the allergy and any prescribed ingredient."""
    matches = []
    own_record = tuple(review.rx.lookup.record_ids)
    for name in review.rx.ingredients:
        mine = classes_of(name)
        shared = sorted(groups & mine)
        class_ids = tuple(f"allergy_classes:{g}" for g in shared)
        if name in drugs:
            matches.append(
                Match("same_drug", name, next(iter(shared), None), class_ids + own_record)
            )
        elif shared:
            if name != "aspirin" and "nsaids" in shared:
                class_ids += ("allergy_classes:aspirin-to-nsaids",)
            matches.append(Match("same_class", name, shared[0], class_ids))
        for row in _rows("cross_reactivity"):
            data = row.data
            if data["allergy_class"] in groups and data["allergy_class"] not in mine:
                if name in row.ingredients or data["drug_class"] in mine:
                    matches.append(Match(data["strength"], name, data["allergy_class"], (row.id,)))
    closeness = list(policy.ALLERGY_SEVERITY)
    return min(matches, key=lambda m: closeness.index(m.relation), default=None)


def _grade(reaction: str | None, match: Match) -> str:
    text = (reaction or "").lower()
    if (
        match.allergy_class == "opioids"
        and not _has("severe", text)
        and not _has("immediate", text)
    ):
        if any(word in text for word in policy.OPIOID_INTOLERANCE) and "rash" not in text:
            return "intolerance"
    return next((grade for grade in policy.REACTION_WORDS if _has(grade, text)), "unknown")


def _has(grade: str, text: str) -> bool:
    return any(
        not re.search(r"\b(?:no|not|without|denies)\b[^,;.]*$", text[: m.start()])
        for word in policy.REACTION_WORDS[grade]
        for m in re.finditer(rf"\b{word}", text)
    )


def _tolerated(review: Review, allergy: Allergy, match: Match) -> bool:
    text = f"{allergy.substance} {allergy.reaction or ''}".lower()
    found = re.search(r"(?<!not )(?<!n't )\btolerat\w+\b([^.;]*)", text)
    if not found:
        return False
    names = [match.ingredient, review.rx.label]
    for group in classes_of(match.ingredient) - set(policy.EXTRA_CLASSES):
        names += store().get(f"allergy_classes:{group}").data["aliases"]
    return word_in(names, found[1]) is not None


def _unknown_allergy(review: Review, allergy: Allergy, substance: str) -> Finding | None:
    groups = {g for i in review.rx.ingredients for g in classes_of(i)} - set(policy.EXTRA_CLASSES)
    side_effect = _has("intolerance", (allergy.reaction or "").lower())
    if side_effect or word_in(policy.UNRELATED_ALLERGENS, substance) or not groups:
        review.note("allergy", f'Allergy "{allergy.substance}" is not related to this drug.')
        return None
    return unverifiable(
        review.rx.ingredients,
        f'The recorded allergy "{allergy.substance}" is not recognized, so it could not be '
        f"checked against {review.rx.label}.",
    )
