"""Everything the checks share: the case, resolved drugs, parsed directions and the trail."""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cache, cached_property
from typing import Any

from pydantic import BaseModel

from core.audit import AuditLog
from core.schemas import CaseInput, Evidence, Finding, FindingType, Severity
from rules import policy
from rules.directions import Directions, parse_directions
from tools import DrugLookup, lookup_drug
from tools.store import known_ingredients, store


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
    return classes | {name: frozenset(m) for name, m in policy.EXTRA_CLASSES.items()}


def classes_of(ingredient: str) -> set[str]:
    return {name for name, members in drug_classes().items() if ingredient in members}


@dataclass(frozen=True)
class Med:
    """A prescribed, current or recently filled medicine."""

    text: str
    lookup: DrugLookup
    directions: Directions | None
    ingredients: tuple[str, ...]  # from the table, or recognized by class membership only
    source: str = "prescribed"

    @property
    def known(self) -> bool:
        return self.lookup.status == "resolved"

    @property
    def label(self) -> str:
        return self.lookup.drug or (self.ingredients[0] if self.ingredients else self.text)


_SIG_START = re.compile(
    r"(?i)[\s,(-]+(?=(?:take|daily|once|twice|every|bid|tid|qid|qd|qhs|q\d+h|prn|as needed|po|"
    r"by mouth|at bedtime|nightly|weekly|three times|\d+ (?:tab|cap|puff))\b)"
)


def name_only(text: str) -> str:
    """ "Amiodarone 200 mg tablet" -> "amiodarone", for naming a drug outside the tables."""
    return re.split(r"[\s,(]*\d", text)[0].strip().lower() or text.strip().lower() or "unknown"


def with_generic_names(text: str) -> str:
    for brand, generic in policy.BRANDS.items():
        text = re.sub(rf"(?i)\b{re.escape(brand)}\b", generic, text)
    return text


def resolve(text: str) -> tuple[DrugLookup, str | None]:
    """Look up a drug. If that fails, retry with a brand swapped for its generic name, then with
    directions split off ("warfarin 5 mg daily"), which are returned as the second value."""
    first = lookup_drug(text)
    if first.status == "resolved":
        return first, None
    renamed = with_generic_names(text)
    if renamed != text and (found := lookup_drug(renamed)).status == "resolved":
        return found, None
    if cut := _SIG_START.search(renamed):
        found = lookup_drug(renamed[: cut.start()])
        if found.status == "resolved":
            return found, renamed[cut.end() :].strip(" )")
    return first, None


def make_med(text: str, directions: str | None, source: str) -> Med:
    lookup, trailing = resolve(text)
    ingredients = tuple(lookup.ingredients)
    if not ingredients:
        members = sorted({m for group in drug_classes().values() for m in group})
        renamed = with_generic_names(text)
        ingredients = tuple(m for m in members if word_in([m], renamed))
    sig = directions or trailing
    if trailing and not directions and not re.match(r"(?i)take|\d", trailing):
        sig = f"take 1 {trailing}"  # "warfarin 5 mg daily" means one 5 mg dose daily
    return Med(text, lookup, parse_directions(sig) if sig else None, ingredients, source)


@dataclass
class Review:
    """State for one case. Checks read it, and write only through `call` and `note`."""

    case: CaseInput
    audit: AuditLog = field(default_factory=AuditLog)
    notes: list[str] = field(default_factory=list)  # for the rationale: known, but not findings
    counseling: list[str] = field(default_factory=list)

    def call(self, tool: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run a tool and record its input and result."""
        result = tool(*args, **kwargs)
        self.audit.record(
            self.case.id,
            tool.__name__,
            args=args,
            kwargs=kwargs,
            result=result.model_dump(mode="json") if isinstance(result, BaseModel) else result,
        )
        return result

    def note(self, check: str, text: str) -> None:
        """Record something that was weighed and is not a finding."""
        if text not in self.notes:
            self.notes.append(text)
            self.audit.record(self.case.id, "not_a_finding", check=check, reason=text)

    def counsel(self, text: str) -> None:
        if text not in self.counseling:
            self.counseling.append(text)

    @cached_property
    def rx(self) -> Med:
        rx = self.case.prescription
        return self._make(rx.drug, rx.directions, "prescribed")

    def _make(self, text: str, directions: str | None, source: str) -> Med:
        med = make_med(text, directions, source)
        self.audit.record(
            self.case.id,
            "lookup_drug",
            source=source,
            args=[text],
            result=med.lookup.model_dump(mode="json"),
            directions=med.directions.model_dump(mode="json") if med.directions else None,
        )
        return med

    @cached_property
    def current(self) -> list[Med]:
        """Medicines the patient is taking: the profile list, plus fills that have not run out."""
        meds = [
            self._make(m.drug, m.directions, "current medication")
            for m in self.case.patient.current_medications
        ]
        listed = {m.ingredients or (m.text.lower(),) for m in meds}
        for med, fill in self.fills:
            runs_out = fill.date_filled + timedelta(days=fill.days_supply)
            key = med.ingredients or (med.text.lower(),)
            if key not in listed and fill.date_filled <= self.case.as_of < runs_out:
                listed.add(key)
                meds.append(med)
        return meds

    @cached_property
    def fills(self) -> list[tuple[Med, Any]]:
        return [
            (self._make(f.drug, None, "recent fill"), f) for f in self.case.patient.fill_history
        ]

    def same_drug(self, med: Med) -> bool:
        """The same ingredients as the prescribed drug, or the same words if it is unknown."""
        if self.rx.ingredients or med.ingredients:
            return set(med.ingredients) == set(self.rx.ingredients)
        return med.text.lower().split()[:1] == self.rx.text.lower().split()[:1]

    @cached_property
    def established(self) -> bool:
        """The patient already takes, or has filled, the prescribed drug."""
        return any(map(self.same_drug, self.current)) or any(
            self.same_drug(med) for med, _ in self.fills
        )

    @cached_property
    def conditions(self) -> list[str]:
        """Recorded conditions in lower case, with common abbreviations spelled out."""
        found = []
        for text in self.case.patient.conditions:
            text = text.lower()
            for pattern, plain in policy.CONDITION_SYNONYMS.items():
                text = re.sub(pattern, plain, text)
            found.append(text)
        return found

    def condition_matching(self, pattern: str) -> str | None:
        """The recorded condition that matches, ignoring "no history of ..." and the like."""
        for text in self.conditions:
            for match in re.finditer(pattern, text):
                if not re.search(policy.NOT_THIS_PATIENT, text[: match.start()]):
                    return text
        return None

    @cached_property
    def kidney_disease(self) -> bool:
        return self.condition_matching("|".join(policy.KIDNEY_TERMS)) is not None

    @cached_property
    def crcl(self) -> float | None:
        """Recorded CrCl, or the highest value a written kidney disease stage allows."""
        if self.case.patient.crcl_ml_min is not None:
            return self.case.patient.crcl_ml_min
        if self.kidney_disease:
            for pattern, ceiling in policy.KIDNEY_STAGE_CEILING:
                if self.condition_matching(pattern):
                    self.note(
                        "kidney", f"CrCl not recorded; taken as at most {ceiling:g} from the stage."
                    )
                    return ceiling
        return None


def make_finding(
    type_: FindingType,
    severity: Severity,
    ingredients: Iterable[str],
    description: str,
    record_ids: Iterable[str] = (),
) -> Finding:
    """Build a finding, citing only records that support it (matching type and drug)."""
    bare = Finding(
        type=type_,
        severity=severity,
        ingredients=list(dict.fromkeys(ingredients)),
        description=description,
    )
    cited = [r for r in dict.fromkeys(record_ids) if store().supports(r, bare)]
    return bare.model_copy(update={"evidence": [Evidence(record_id=r) for r in cited]})


def unverifiable(ingredients: Iterable[str], description: str, *record_ids: str) -> Finding:
    return make_finding(
        FindingType.UNVERIFIABLE,
        policy.UNVERIFIABLE_SEVERITY,
        ingredients,
        description,
        record_ids,
    )


def is_known(ingredients: Iterable[str]) -> bool:
    return set(ingredients) <= known_ingredients()
