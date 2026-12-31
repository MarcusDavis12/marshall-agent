"""Allergy check: same drug, same class, and cross-reactivity between classes."""

import re
from dataclasses import dataclass
from functools import cache

from core.schemas import Allergy, Finding, FindingType, Severity
from rules import policy
from rules.context import Review, make_finding, unverifiable
from rules.names import Names, classes_of, drug_names, read, tokens, word_in
from tools.store import store

ORDER = list(Severity)
_FILLER = policy.ALLERGEN_FILLER_WORDS


@dataclass(frozen=True)
class Match:
    relation: str  # a key of policy.ALLERGY_SEVERITY
    ingredient: str
    allergy_class: str | None
    record_ids: tuple[str, ...]


def check(review: Review) -> list[Finding]:
    findings: dict[tuple[str, ...], Finding] = {}
    for allergy in review.case.patient.allergies:
        for allergen in _allergens(allergy.substance):
            found = _check_one(review, Allergy(substance=allergen, reaction=allergy.reaction))
            review.audit.record(
                review.case.id,
                "check_allergy",
                substance=allergen,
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


def _allergens(substance: str) -> list[str]:
    """Each allergen in one entry: "NKDA except penicillin and latex" -> penicillin, latex."""
    names = allergen_names()
    if tokens(substance) in names:
        return [substance]
    substance = re.sub(rf"(?<!\w)(?:{policy.NO_ALLERGY})(?!\w)", ";", substance.lower())
    split = r"[;,.&+\n]+|(?<!\w)(?:and|except(?: for)?|but|other than|also|or)(?!\w)"
    parts = (part.strip(" -:()") for part in re.split(split, substance))
    return [part for part in parts if part]


@cache
def allergen_names() -> Names:
    """Drug names plus the names of drug classes, which are read as "class:<name>"."""
    names = dict(drug_names())
    for alias, groups in policy.ALLERGY_GROUPS.items():
        for text in (alias, f"{alias}s"):
            names[tokens(text)] = frozenset(f"class:{g}" for g in groups)
    for row in _rows("membership"):
        group = row.id.split(":")[1]
        for alias in (*row.data["aliases"], group.removesuffix("s").replace("-", " ")):
            if tokens(alias) not in names:
                names[tokens(alias)] = frozenset({f"class:{group}"})
    return names


@cache
def _unrelated_names() -> Names:
    words = (*policy.UNRELATED_ALLERGENS, *policy.UNRELATED_DRUG_ALLERGENS)
    return {tokens(form): frozenset({w}) for w in words for form in (w, f"{w}s", f"{w}es")}


def _check_one(review: Review, allergy: Allergy) -> Finding | None:
    substance = allergy.substance
    if re.fullmatch(policy.NOT_ALLERGIC_TO, substance):
        review.note("allergy", f'The profile says "{substance}".')
        return None
    reading = read(substance, allergen_names(), _FILLER)
    named = {n.removeprefix("class:") for n in reading.names if n.startswith("class:")}
    drugs = {n for n in reading.names if not n.startswith("class:")}
    families = named & set(policy.EXTRA_CLASSES)
    groups = named - families
    groups |= {g for d in drugs for g in classes_of(d) if g not in policy.EXTRA_CLASSES}
    # "Statins" names the prescribed statin itself.
    drugs |= {i for i in review.rx.ingredients if classes_of(i) & families}

    match = _best_match(review, drugs, groups)
    if match:
        found = _judge(review, allergy, match)
    else:
        found = _same_family(review, allergy, drugs)
    if found is None and (reading.leftover or not (drugs or groups)):
        return _unknown_allergy(review, allergy, reading.leftover)
    return found


def _judge(review: Review, allergy: Allergy, match: Match) -> Finding | None:
    """How serious is it that the prescribed drug matches this allergy?"""
    grade = _grade(allergy.reaction, match)
    severity = policy.ALLERGY_SEVERITY[match.relation][grade]
    if grade == "intolerance" and match.allergy_class == "ace-inhibitors":
        if "cough" in (allergy.reaction or "").lower():
            severity = policy.ACE_COUGH_SEVERITY
    cross = match.relation in ("strong", "moderate", "weak")
    reaction = allergy.reaction or "reaction not recorded"
    if cross and review.established:
        review.note(
            "allergy", f"Already takes {review.rx.label} despite {allergy.substance} allergy."
        )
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


def _same_family(review: Review, allergy: Allergy, drugs: set[str]) -> Finding | None:
    """A reaction to a close relative (simvastatin, then atorvastatin). No record says whether
    it carries over, so a reaction that is not just a side effect needs a person."""
    for name in review.rx.ingredients:
        shared = classes_of(name) & set(policy.EXTRA_CLASSES)
        if not any(classes_of(d) & shared for d in drugs):
            continue
        if review.established or _reaction_grade(allergy.reaction) == "intolerance":
            review.note("allergy", f"{allergy.substance} is related to {name}; not a concern.")
            return None
        return unverifiable(
            [name],
            f"Reaction to {allergy.substance} ({allergy.reaction or 'reaction not recorded'}): "
            f"{name} is a close relative, and no record says whether it is safe.",
            "policy:unchecked-allergy",
        )
    return None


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
    if match.allergy_class == "opioids":
        # Itching from an opioid is usually a side effect. Read it as one, then grade the rest.
        for word in policy.OPIOID_INTOLERANCE:
            text = re.sub(rf"\b{word}\w*", "nausea", text)
    return _reaction_grade(text)


def _reaction_grade(reaction: str | None) -> str:
    """The most serious grade in the text. "Mild" and "intolerance" need every word understood."""
    text = (reaction or "").lower().replace("’", "'")
    for grade in ("severe", "immediate"):
        if _has(grade, text):
            return grade
    if not (_has("mild", text) or _has("intolerance", text)):
        return "unknown"
    rest = re.sub(r"\b(?:no|not|without|denies)\b[^,;.]*", " ", text)
    rest = re.sub(r"\d+", " ", rest)
    for grade in ("mild", "intolerance"):
        for word in policy.REACTION_WORDS[grade]:
            rest = re.sub(rf"\b{word}\w*", " ", rest)
    if set(re.findall(r"[a-z']+", rest)) - policy.REACTION_FILLER_WORDS - _drug_words():
        return "unknown"
    return "mild" if _has("mild", text) else "intolerance"


@cache
def _drug_words() -> frozenset[str]:
    """A drug name inside a reaction ("rash; since tolerated cephalexin") is understood."""
    return frozenset(word for name in allergen_names() for word in name)


def _has(grade: str, text: str) -> bool:
    return any(
        not re.search(r"\b(?:no|not|without|denies)\b[^,;.]*$", text[: m.start()])
        for word in policy.REACTION_WORDS[grade]
        for m in re.finditer(rf"\b{word}", text)
    )


# Any doubt or negation in the same clause: "unable to tolerate", "never tolerated", "if".
_NOT_TOLERATED = (
    r"\b(?:no|not|never|unable|cannot|can't|couldn't|didn't|doesn't|won't|hasn't|wasn't|if|unless|"
    r"unclear|unsure|unknown|whether|uncertain|possibly|maybe|may|might|poorly|barely|until|"
    r"stopped|failed|partially|hardly|un\w*|intoler\w*|except)\b|\?"
)


def _tolerated(review: Review, allergy: Allergy, match: Match) -> bool:
    names = [match.ingredient, review.rx.label]
    for group in classes_of(match.ingredient) - set(policy.EXTRA_CLASSES):
        names += store().get(f"allergy_classes:{group}").data["aliases"]
    names += [" ".join(n) for n, i in drug_names().items() if i == {match.ingredient}]
    return any(
        re.search(r"\btolerat(?:ed|es|ing)\b", clause)
        and not re.search(_NOT_TOLERATED, clause)
        and word_in(names, clause[clause.index("tolerat") :])
        for clause in re.split(r"[.;,]", (allergy.reaction or "").lower())
    )


def _unknown_allergy(review: Review, allergy: Allergy, leftover: str) -> Finding | None:
    """Only a common allergen that is clearly unrelated may be dismissed without being known."""
    unrelated = read(leftover or allergy.substance, _unrelated_names(), _FILLER)
    if unrelated.names and not unrelated.leftover:
        review.note("allergy", f'Allergy "{allergy.substance}" is not related to this drug.')
        return None
    return unverifiable(
        review.rx.ingredients,
        f'The recorded allergy "{allergy.substance}" is not recognized, so it could not be '
        f"checked against {review.rx.label}. It may be a misspelling.",
        "policy:unchecked-allergy",
    )
