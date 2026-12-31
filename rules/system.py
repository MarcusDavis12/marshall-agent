"""The rules-only system: every check, then one decision."""

from core.audit import AuditLog
from core.schemas import Action, CaseInput, Finding, FindingType, Recommendation, Severity
from rules import (
    allergy,
    contraindications,
    dose,
    duplication,
    interaction,
    notes,
    quantity,
    refills,
)
from rules.context import Review
from rules.decide import action_for, decide

CHECKS = {
    "allergy": allergy.check,
    "dose": dose.check,
    "interaction": interaction.check,
    "duplication": duplication.check,
    "refill timing": refills.check_timing,
    "controlled substance": refills.check_controlled,
    "contraindication": contraindications.check,
    "quantity": quantity.check,
    "prescription text": notes.check,
    "facts in the notes": notes.check_facts,
    "unlisted medicines": interaction.check_unlisted,  # last: see its docstring
}
ORDER = list(Severity)
QUESTIONS = {
    FindingType.ALLERGY: "Please confirm the allergy history or choose an alternative.",
    FindingType.DOSE: "Please confirm the intended dose and frequency.",
    FindingType.INTERACTION: "Please advise how you would like to proceed.",
    FindingType.DUPLICATION: "Should the patient take both, or does one replace the other?",
    FindingType.CONTROLLED_SUBSTANCE: "Please confirm or correct the prescription.",
    FindingType.CONTRAINDICATION: "Please confirm this is intended or choose an alternative.",
    FindingType.UNVERIFIABLE: "Please provide or correct this information.",
}


class RulesOnlySystem:
    name = "rules_only"

    def __init__(self, audit: AuditLog | None = None):
        self.audit = audit

    def review(self, case: CaseInput) -> Recommendation:
        review = Review(case, self.audit if self.audit is not None else AuditLog())
        findings: list[Finding] = []
        for name, check in CHECKS.items():
            found = check(review)
            review.audit.record(
                case.id, f"check:{name}", findings=[f.model_dump(mode="json") for f in found]
            )
            findings += found
        findings = _drop_repeats(findings)
        findings.sort(key=lambda f: ORDER.index(f.severity))
        review.require_counseling()
        also = [Action.ESCALATE] if review.for_pharmacist else []
        if review.counseling_required:
            also.append(Action.COUNSEL_AND_APPROVE)
        action = decide(findings, also)
        for_prescriber = [f for f in findings if f not in review.for_pharmacist]
        recommendation = Recommendation(
            case_id=case.id,
            action=action,
            findings=findings,
            rationale=_rationale(findings, review.notes),
            counseling=review.counseling,
            message_to_prescriber=_message(case, action, for_prescriber),
        )
        review.audit.record(
            case.id, "recommendation", result=recommendation.model_dump(mode="json")
        )
        return recommendation


def _drop_repeats(findings: list[Finding]) -> list[Finding]:
    """One underlying problem, one finding."""
    ace_allergy = any(
        f.type == FindingType.ALLERGY and "lisinopril" in f.ingredients for f in findings
    )
    kept = []
    for finding in findings:
        cited = {e.record_id for e in finding.evidence}
        # Angioedema recorded both as an allergy and as a condition.
        if ace_allergy and "contraindications:lisinopril:angioedema" in cited:
            continue
        kept.append(finding)
    return kept


def _rationale(findings: list[Finding], notes: list[str]) -> str:
    if findings:
        text = " ".join(f"{f.severity.capitalize()} {f.type}: {f.description}" for f in findings)
    else:
        text = "No problem was found by the checks. The tables are limited, so this is not proof."
    if notes:
        text += " Also considered: " + " ".join(notes)
    return text


def _message(case: CaseInput, action: Action, findings: list[Finding]) -> str | None:
    """Questions for the prescriber. Prescription notes are never quoted."""
    questions = [f for f in findings if action_for(f) == Action.CLARIFY]
    if action in (Action.APPROVE, Action.COUNSEL_AND_APPROVE) or not questions:
        return None
    rx = case.prescription
    lines = [
        f"Before filling {rx.drug} (quantity {rx.quantity:g}, written {rx.date_written}), "
        "we need your help with the following:"
    ]
    lines += [f"{n}. {f.description} {QUESTIONS[f.type]}" for n, f in enumerate(questions, start=1)]
    return "\n".join(lines)
