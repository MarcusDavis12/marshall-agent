"""Find drug names inside free text such as "warfarin 5 mg (managed by Coumadin clinic)".

Names must match exactly. A misspelling is never turned into a drug: it is left over, and
whatever is left over is reported as not understood.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache

from rules import policy
from tools import DrugLookup, lookup_drug
from tools.drugs import FILLER_WORDS, FORM_WORDS, RELEASE_WORDS, SALT_WORDS
from tools.store import store

Names = Mapping[tuple[str, ...], frozenset[str]]


@dataclass(frozen=True)
class Reading:
    names: frozenset[str]  # what was recognized
    leftover: str  # words that are neither a name nor known to be harmless


def word_in(words: Iterable[str], text: str) -> str | None:
    """The first of `words` that appears in `text` as a whole word (or its plural)."""
    text = text.lower()
    return next(
        (w for w in words if re.search(rf"(?<!\w){re.escape(w.lower())}(?:s|es)?(?!\w)", text)),
        None,
    )


@cache
def drug_classes() -> dict[str, frozenset[str]]:
    """Class name -> member ingredients, for recognizing drugs outside the drug table."""
    classes = {
        row.id.split(":")[1]: frozenset(m.lower() for m in row.data["members"])
        for row in store().table("allergy_classes")
        if row.data["kind"] == "membership"
    }
    for name, members in policy.EXTRA_CLASSES.items():
        classes[name] = frozenset(members) | _table_members(policy.TABLE_CLASSES.get(name, ()))
    return classes


def _table_members(table_classes: Iterable[str]) -> frozenset[str]:
    """Listed drugs in these table classes, without those the table keeps out of duplicates."""
    return frozenset(
        ingredient
        for row in store().table("drugs")
        for ingredient, named in row.data["classes_by_ingredient"].items()
        if set(named) & set(table_classes) - set(row.data.get("duplicate_class_exclusions") or ())
    )


def classes_of(ingredient: str) -> set[str]:
    return {name for name, members in drug_classes().items() if ingredient in members}


def tokens(text: str) -> tuple[str, ...]:
    text = text.lower().replace("’", "").replace("'", "")
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = re.sub(r"\bvit(?:s|amins?)?\b\.?[ -]*(?=[a-e]\d{0,2}\b)", "vitamin ", text)
    text = re.sub(r"(?<=\bvitamin [bd])[- ](?=\d{1,2}\b)", "", text)
    return tuple(re.findall(r"#?\w+(?:\.\d+)?", text))


@cache
def drug_names() -> Names:
    """Every generic and brand name the tables or policy.py know -> its ingredients."""
    names: dict[tuple[str, ...], frozenset[str]] = {}
    for brand, generic in policy.BRANDS.items():
        names[tokens(brand)] = frozenset(generic.split("/"))
        names |= {tokens(g): frozenset({g}) for g in generic.split("/")}
    for members in drug_classes().values():
        names |= {tokens(m): frozenset({m}) for m in members}
    for row in store().table("drugs"):
        aliases = row.data.get("unsourced_aliases", [])
        for name in (*row.data["brand_names"], *row.data["synonyms"], *aliases):
            names[tokens(name)] = frozenset(row.ingredients)
    for row in store().table("drugs"):
        names |= {tokens(i): frozenset({i}) for i in row.ingredients}
    return names


_AMOUNT = re.compile(
    r"#?\d[\d.]*(?:mg|mcg|ug|g|gm|ml|l|meq|units?|iu|hr?|x|%|st|nd|rd|th|am|pm)?|(?:q\d+h?)"
)
_HARMLESS = frozenset(
    {*FORM_WORDS, *RELEASE_WORDS, *SALT_WORDS, *FILLER_WORDS, *policy.MEDICINE_COMMENT_WORDS}
)


def read(text: str, names: Names, harmless: frozenset[str] = _HARMLESS) -> Reading:
    """Read left to right, longest known name first."""
    words = tokens(text)
    longest = max(map(len, names))
    found: set[str] = set()
    leftover: list[str] = []
    i = 0
    while i < len(words):
        size = next((n for n in range(longest, 0, -1) if words[i : i + n] in names), 0)
        if size:
            found |= names[words[i : i + size]]
        elif words[i] not in harmless:
            is_number = re.fullmatch(r"#\d", words[i]) is None and _AMOUNT.fullmatch(words[i])
            if not is_number:
                leftover.append(words[i])
        elif (
            words[i] in ("dr", "doctor")
            and i + 1 < len(words)
            and words[i + 1 : i + 2] not in names
        ):
            i += 1  # "Dr. Smith" is a prescriber, not a second medicine
        i += size or 1
    return Reading(frozenset(found), " ".join(leftover))


def read_medicine(text: str) -> Reading:
    return read(text, drug_names())


@cache
def _low_risk_names() -> Names:
    return {tokens(name): frozenset({name}) for name in policy.LOW_RISK_UNLISTED}


def low_risk(text: str, prescribed: Iterable[str]) -> bool:
    """Only products on the low-risk list, with no other word that could be a medicine."""
    reading = read(text, _low_risk_names())
    if reading.leftover or not reading.names:
        return False
    return not any(set(prescribed) & policy.LOW_RISK_EXCEPT.get(n, set()) for n in reading.names)


_SIG_START = re.compile(
    r"(?i)[\s,(-]+(?=(?:take|daily|once|twice|every|bid|tid|qid|qd|qhs|q\d+h|prn|as needed|po|"
    r"by mouth|at bedtime|nightly|weekly|three times|inject|inhale|apply|use|"
    r"\d+ (?:tab(?:let)?s?|cap(?:sule)?s?|puffs?|sprays?|units?|patch(?:es)?|inhalations?)"
    r"(?= (?:in|once|twice|daily|every|at|nightly|with|before|weekly|sub|each|by|per|tid|bid|q))"
    r")\b)"
)


def name_only(text: str) -> str:
    """ "Amiodarone 200 mg tablet" -> "amiodarone", for naming a drug outside the tables."""
    return re.split(r"[\s,(]*\d", text)[0].strip().lower() or text.strip().lower() or "unknown"


def with_generic_names(text: str) -> str:
    for brand, generic in policy.BRANDS.items():
        text = re.sub(rf"(?i)(?<!\w){re.escape(brand)}(?!\w)", generic, text)
    return text


def resolve(text: str) -> tuple[DrugLookup, str | None]:
    """Look up a drug. If that fails, retry with a brand swapped for its generic name, then with
    directions split off ("warfarin 5 mg daily"), which are returned as the second value."""
    first = lookup_drug(text)
    if first.status == "resolved":
        return first, None
    renamed = with_generic_names(text)
    # The lookup knows vials and pens, but not the plain word "injection".
    renamed = re.sub(r"(?i)\b(?:injectable solution|injection|injectable)\b", "vial", renamed)
    if renamed != text and (found := lookup_drug(renamed)).status == "resolved":
        return found, None
    if cut := _SIG_START.search(renamed):
        found = lookup_drug(renamed[: cut.start()])
        if found.status == "resolved":
            return found, renamed[cut.end() :].strip(" )")
    return first, None
