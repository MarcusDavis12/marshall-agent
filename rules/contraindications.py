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
        excused = ""
        for condition in review.conditions_matching(terms):
            if not _excused(review, row.id, terms, condition):
                return severity, f"condition: {condition}"
            excused = f'"{condition}" is not the situation this warning covers.'
        return None, excused
    return None, ""


def _excused(review: Review, row_id: str, terms: str, condition: str) -> bool:
    """Clear evidence that the warning does not apply. Doubt is never enough."""
    if event := policy.OLD_EVENT_ROWS.get(row_id):
        rest = re.sub(event, " ", condition)  # "afib, MI 2010": the first one still counts
        return _long_ago(review, event, condition) and not re.search(terms, rest)
    if row_id in policy.HEART_BLOCK_ROWS:
        paced = any(
            re.search(policy.PACEMAKER_PRESENT, text)
            and not re.search(policy.PACEMAKER_DOUBT, text)
            for text in (condition, *review.conditions)
        )
        pacing_doubt = any(
            "pacemaker" in text and re.search(policy.PACEMAKER_DOUBT, text)
            for text in review.conditions
        )
        if re.search(r"shock|decompensated", condition):
            return False
        mild = re.search(policy.MILD_HEART_BLOCK, condition)
        return bool(paced and not pacing_doubt) or bool(
            mild and not re.search(policy.SERIOUS_HEART_BLOCK, condition)
        )
    return False


def _long_ago(review: Review, event: str, condition: str) -> bool:
    """A date or "10 years ago" written right after every mention of the event."""
    if re.search(policy.RECENT_WORDS, condition):
        return False
    mentions = len(re.findall(event, condition))
    dated = re.findall(
        rf"{event}(?: surgery)?[ ,(]*(?:x ?\d )?(?:in |done |from )?(?:"
        r"(?:\d{1,2}[/-](?:\d{1,2}[/-])?)?((?:19|20)\d\d)|"
        r"(\d+) (?:years?|yrs?) ago)\b",
        condition,
    )
    this_year = review.case.as_of.year
    # A bare year counts only if the event must be more than OLD_EVENT_YEARS ago.
    ages = [this_year - int(y) - 1 if y else int(n) for y, n in dated]
    return bool(ages) and len(ages) == mentions and min(ages) >= policy.OLD_EVENT_YEARS


def _pregnant_condition(review: Review) -> str | None:
    """A condition that says the patient is pregnant, unlike "pregnancy prevention"."""
    return next(
        (text for text in review.conditions if says_pregnant(text, review.case.as_of.year)), None
    )


def says_pregnant(text: str, this_year: int) -> bool:
    # A pregnancy dated this year or last may be the current one, so its date is not used.
    text = re.sub(rf"\b(?:{this_year}|{this_year - 1})\b", "", text)
    rest = re.sub(policy.NOT_PREGNANT_WORDS, " ", text)
    if re.search(policy.PREGNANCY_WORDS, rest):
        return True
    shorthand = re.search(policy.PREGNANCY_SHORTHAND, rest)
    return bool(shorthand) and not re.search(policy.NOT_SHORTHAND, rest)


def _pregnancy(review: Review, row: Record, severity: Severity) -> tuple[Severity | None, str]:
    patient = review.case.patient
    recorded = _pregnant_condition(review)
    if patient.pregnant is None and not recorded:
        low, high = policy.COUNSEL_PREGNANCY_AGES
        if patient.sex == "female" and low <= patient.age <= high:
            review.counsel(f"Tell us if you are or may be pregnant. {row.data['summary']}")
            return None, "pregnancy status is not recorded."
        return None, ""
    if patient.pregnant is False and not recorded:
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
    conflict = " (the profile also says not pregnant)" if patient.pregnant is False else ""
    return severity, "pregnancy" + (f", week {week}" if week else "") + conflict


def _week(review: Review) -> int | None:
    """Latest week of pregnancy that the recorded conditions allow: "39 weeks", "39w1d"."""
    weeks = []
    for text in review.conditions:
        if says_pregnant(text, review.case.as_of.year):
            weeks += [
                int(found)
                for found in re.findall(
                    r"\b(\d{1,2})(?: ?\d/7)?[- ]?(?:weeks?|wks?|w|ga)(?![a-fh-z])", text
                )
                if 1 <= int(found) <= 43
            ]
        for pattern, week in ((r"first|1st", 13), (r"second|2nd", 27), (r"third|3rd", 40)):
            if re.search(rf"\b(?:{pattern}) trimester", text):
                weeks.append(week)
    return max(weeks, default=None)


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
                "policy:missing-patient-facts",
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
