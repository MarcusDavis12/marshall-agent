"""Contraindications: pregnancy, kidney function, age and conditions."""

import re

from core.records import Record
from core.schemas import Finding, FindingType, Severity
from rules import policy
from rules.amounts import amounts
from rules.context import Review, make_finding, unverifiable
from tools.store import store


def check(review: Review) -> list[Finding]:
    findings = []
    for row in store().table("contraindications"):
        names = [i for i in review.rx.ingredients if i in row.ingredients]
        if not names:
            continue
        severity, reason = _applies(review, row)
        review.audit.record(
            review.case.id, "check_contraindication", record=row.id, severity=severity, why=reason
        )
        if severity is None:
            if reason:
                review.note("contraindication", f"{', '.join(names)}: {reason}")
            continue
        findings.append(
            make_finding(
                FindingType.CONTRAINDICATION,
                severity,
                names,
                f"{', '.join(names)} with {reason}: {row.data['summary']}",
                [row.id],
            )
        )
    return findings + _kidney_unknown(review)


def _applies(review: Review, row: Record) -> tuple[Severity | None, str]:
    """Severity if the row applies, and why. A reason with no severity is worth logging."""
    patient, kind, criterion = review.case.patient, row.data["kind"], row.data["criterion"]
    severity = Severity(row.data["severity"])
    if kind == "age":
        if patient.age < criterion["age_below"]:
            return severity, f"age {patient.age:g}"
    elif kind == "renal":
        crcl = review.crcl
        if crcl is not None and criterion.get("crcl_min", 0) <= crcl < criterion["crcl_below"]:
            if row.id in policy.NEW_START_ONLY and review.established:
                return None, f"CrCl {crcl:g}: already taking it, so benefit should be reassessed."
            return severity, f"CrCl {crcl:g}"
    elif kind == "pregnancy":
        return _pregnancy(review, row, severity)
    elif kind == "condition":
        terms = "|".join(
            rf"\b{re.escape(t)}(?:s|es|ing|ding)?\b" for t in criterion["condition_terms"]
        )
        condition = review.condition_matching(terms)
        if condition:
            exception = policy.CONDITION_EXCEPTIONS.get(row.id)
            if exception and re.search(exception, condition):
                return None, f'"{condition}" is not the situation this warning covers.'
            return severity, f"condition: {condition}"
    return None, ""


def _pregnancy(review: Review, row: Record, severity: Severity) -> tuple[Severity | None, str]:
    patient = review.case.patient
    recorded = review.condition_matching(r"\bpregnan|\bprenatal|\bgestation|\btrimester")
    if patient.pregnant is None and not recorded:
        low, high = policy.COUNSEL_PREGNANCY_AGES
        if patient.sex == "female" and low <= patient.age <= high:
            review.counsel(f"Tell us if you are or may be pregnant. {row.data['summary']}")
            return None, "pregnancy status is not recorded."
        return None, ""
    if patient.pregnant is False:
        return None, ""
    if "aspirin" in row.ingredients:
        daily = amounts(review.rx).daily_mg("aspirin")
        if daily and daily <= policy.LOW_DOSE_ASPIRIN_PREGNANCY_MG:
            return None, "low-dose aspirin is often prescribed on purpose in pregnancy."
    week = _week(review)
    if row.id in policy.PREGNANCY_FROM_WEEK:
        first, if_unknown = policy.PREGNANCY_FROM_WEEK[row.id]
        if week is None:
            return if_unknown, "pregnancy (week not recorded)"
        if week < first:
            return None, f"week {week} of pregnancy is before this warning applies."
    if row.id in policy.PREGNANCY_BEFORE_WEEK:
        last, if_unknown = policy.PREGNANCY_BEFORE_WEEK[row.id]
        if week is None:
            return if_unknown, "pregnancy (week not recorded); applies to early pregnancy."
        if week >= last:
            return None, f"week {week} of pregnancy is after this warning applies."
    return severity, "pregnancy" + (f", week {week}" if week else "")


def _week(review: Review) -> int | None:
    """Latest week of pregnancy that the recorded conditions allow."""
    for text in review.conditions:
        if found := re.search(r"\b(\d{1,2})[- ]?(?:weeks?|wks?)\b", text):
            if re.search(r"pregnan|gestation|prenatal", text):
                return int(found[1])
        for pattern, week in ((r"first|1st", 13), (r"second|2nd", 27), (r"third|3rd", 40)):
            if re.search(rf"\b(?:{pattern}) trimester", text):
                return week
    return None


def _kidney_unknown(review: Review) -> list[Finding]:
    """Kidney function is missing. Policy.py explains when that matters."""
    if review.crcl is not None:
        return []
    names = [i for i in review.rx.ingredients if _has_kidney_limit(i)]
    if not names:
        return []
    older = review.case.patient.age >= policy.KIDNEY_SENSITIVE_AGE and not review.established
    if review.kidney_disease or (older and set(names) & policy.KIDNEY_SENSITIVE_DRUGS):
        why = "has kidney disease" if review.kidney_disease else "is an older adult"
        return [
            unverifiable(
                names,
                f"Kidney function is not recorded. The patient {why}, and {', '.join(names)} "
                "depends on it.",
            )
        ]
    review.note(
        "kidney", f"Kidney function is not recorded; {', '.join(names)} has a kidney limit."
    )
    return []


def _has_kidney_limit(name: str) -> bool:
    return name in policy.KIDNEY_SENSITIVE_DRUGS or any(
        name in row.ingredients and (row.data.get("renal") or row.data.get("kind") == "renal")
        for table in ("dose_limits", "contraindications")
        for row in store().table(table)
    )
