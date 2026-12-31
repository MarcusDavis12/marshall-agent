"""Everything the checks share: the case, resolved drugs, parsed directions and the trail."""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cached_property
from typing import Any

from pydantic import BaseModel

from core.audit import AuditLog
from core.schemas import CaseInput, Evidence, Finding, FindingType, Severity
from rules import policy
from rules.directions import Directions, parse_directions
from rules.names import read_medicine, resolve
from tools import DrugLookup, lookup_drug
from tools.dose import FORM_ROUTES
from tools.store import known_ingredients, store


@dataclass(frozen=True)
class Med:
    """A prescribed, current or recently filled medicine."""

    text: str
    lookup: DrugLookup
    directions: Directions | None
    ingredients: tuple[str, ...]  # from the table, or recognized by name only
    source: str = "prescribed"
    leftover: str = ""  # words that were not understood and could be another medicine

    @property
    def known(self) -> bool:
        return self.lookup.status == "resolved"

    @property
    def label(self) -> str:
        return self.lookup.drug or (self.ingredients[0] if self.ingredients else self.text)

    @cached_property
    def route(self) -> str | None:
        """How the product is used: from its form, or the only route all its products share, or
        the directions. None if it is not certain."""
        if self.lookup.form:
            return _form_route(self.lookup.form)
        row = store().get(self.lookup.record_ids[0]) if self.known else None
        routes = {
            _form_route(product["form"])
            for product in (row.data["products"] if row else ())
            if self.lookup.unit in (None, product["unit"])
        }
        if len(routes) == 1:
            return next(iter(routes))
        written = self.directions.route if self.directions else None
        return written if written in routes else None

    def used_apart_from(self, other: "Med") -> bool:
        """Different sites, at least one of them local: a nasal spray and an inhaler."""
        ours, theirs = self.route, other.route
        known = ours is not None and theirs is not None and ours != theirs
        return known and bool({ours, theirs} & policy.LOCAL_ROUTES)


def _form_route(form: str) -> str:
    words = form.lower()
    if "sublingual" in words:
        return "sublingual"
    return next((route for word, route in FORM_ROUTES.items() if word in words), "oral")


def make_med(text: str, directions: str | None, source: str) -> Med:
    lookup, trailing = resolve(text)
    ingredients, leftover = tuple(lookup.ingredients), ""
    if not ingredients:
        reading = read_medicine(text)
        ingredients, leftover = tuple(sorted(reading.names)), reading.leftover
        if ingredients and source != "prescribed":
            # "warfarin (dose varies)" is still warfarin, though its strength is not clear.
            named = lookup_drug(" ".join(ingredients))
            lookup = named if named.status == "resolved" else lookup
    sig = directions or trailing
    if trailing and not directions and not re.match(r"(?i)take|\d", trailing):
        sig = f"take 1 {trailing}"  # "warfarin 5 mg daily" means one 5 mg dose daily
    return Med(text, lookup, parse_directions(sig) if sig else None, ingredients, source, leftover)


@dataclass
class Review:
    """State for one case. Checks read it, and write only through `call` and `note`."""

    case: CaseInput
    audit: AuditLog = field(default_factory=AuditLog)
    notes: list[str] = field(default_factory=list)  # for the rationale: known, but not findings
    counseling: list[str] = field(default_factory=list)
    counseling_required: bool = False  # never a plain approval, even with no finding
    for_pharmacist: list[Finding] = field(default_factory=list)  # findings that must escalate
    stopped_for: set[str] = field(default_factory=set)  # medicines a serious finding is about
    dose_flagged: bool = False  # the prescribed dose itself is already a finding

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

    def require_counseling(self) -> None:
        """Counseling that some drugs always need, with or without a problem."""
        for name in self.rx.ingredients:
            if text := policy.REQUIRED_COUNSELING.get(name):
                self.counsel(text)
                self.counseling_required = True
                self.note("counseling", f"{name} is never approved without counseling.")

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
            late = int(fill.days_supply * policy.LATE_REFILL_FRACTION)
            runs_out = fill.date_filled + timedelta(days=fill.days_supply + late)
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
        """The same ingredients as the prescribed drug, or the same words if it is unknown. The
        nasal and the inhaled form of one drug are different treatments."""
        if self.rx.used_apart_from(med):
            return False
        if self.rx.ingredients or med.ingredients:
            return set(med.ingredients) == set(self.rx.ingredients)
        return med.text.lower().split()[:1] == self.rx.text.lower().split()[:1]

    @cached_property
    def established(self) -> bool:
        """The patient takes the prescribed drug now, or did recently for long enough. One short
        or old fill does not count."""
        listed = [make_med(m.drug, None, "") for m in self.case.patient.current_medications]
        since = self.case.as_of - timedelta(days=policy.ESTABLISHED_WITHIN_DAYS)
        return any(map(self.same_drug, listed)) or any(
            self.same_drug(med)
            and fill.days_supply >= policy.ESTABLISHED_MIN_DAYS_SUPPLY
            and since <= fill.date_filled + timedelta(days=fill.days_supply)
            for med, fill in self.fills
        )

    @cached_property
    def conditions(self) -> list[str]:
        """Recorded conditions in lower case, with common abbreviations spelled out."""
        found = []
        for text in self.case.patient.conditions:
            text = text.lower()
            for pattern, plain in policy.CONDITION_SYNONYMS.items():
                text = re.sub(pattern, plain, text)
            text = re.sub(r"\b(\w+(?: \w+){0,2}) \1\b", r"\1", text)  # "complete complete"
            for pattern, test, limit, plain in policy.CONDITION_VALUES:
                values = [float(v) for v in re.findall(pattern, text)]
                if any(v < limit if test == "below" else v >= limit for v in values):
                    text = f"{text} ({plain})"
            found.append(text)
        return found

    def conditions_matching(self, pattern: str) -> list[str]:
        """The recorded conditions that match, ignoring "no history of ..." and the like."""
        return [
            text
            for text in self.conditions
            if any(
                not re.search(policy.NOT_THIS_PATIENT, text[: match.start()])
                for match in re.finditer(pattern, text)
            )
        ]

    def condition_matching(self, pattern: str) -> str | None:
        return next(iter(self.conditions_matching(pattern)), None)

    @cached_property
    def kidney_disease(self) -> bool:
        return self.condition_matching(policy.KIDNEY_DISEASE) is not None

    @cached_property
    def crcl(self) -> float | None:
        """The lowest kidney function on the profile: the recorded CrCl, a value written among
        the conditions, or the highest value a written kidney disease stage allows."""
        recorded = self.case.patient.crcl_ml_min
        written = [
            float(match[1])
            for text in self.conditions
            for match in re.finditer(policy.KIDNEY_VALUE, text)
        ]
        written += [
            ceiling
            for text in self.conditions_matching(policy.KIDNEY_DISEASE)
            for pattern, ceiling in policy.KIDNEY_STAGE_CEILING
            if re.search(pattern, text)
        ]
        if not written:
            return recorded
        lowest = min(written)
        if recorded is not None and recorded <= lowest:
            return recorded
        self.note("kidney", f"Kidney function taken as at most {lowest:g} from the conditions.")
        return lowest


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
