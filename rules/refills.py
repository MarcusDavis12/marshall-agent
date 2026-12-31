"""Refill timing and controlled-substance rules."""

import calendar
from datetime import date

from core.schemas import Finding, FindingType
from rules import policy
from rules.amounts import amounts, counts_units
from rules.context import Review, make_finding, unverifiable
from tools import calc_days_supply, calc_refill_timing
from tools.store import policy as policy_record


def check_timing(review: Review) -> list[Finding]:
    """Is there still too much left from an earlier fill of the same drug?"""
    rx, case = review.rx, review.case
    schedule = _schedule(review)
    worst = None
    for med, fill in review.fills:
        if not review.same_drug(med):
            continue
        timing = review.call(
            calc_refill_timing, fill.date_filled, fill.days_supply, case.as_of, bool(schedule)
        )
        if timing.status == "cannot_calculate":
            if schedule:
                return [
                    unverifiable(
                        rx.ingredients,
                        f"Refill timing could not be checked: {timing.message}",
                        "policy:unreadable-prescription",
                    )
                ]
            review.note("refill timing", timing.message)
            continue
        if timing.status == "allowed":
            continue
        if not schedule and _dose_changed(review, med, fill):
            review.note("refill timing", f"Early, but the {rx.label} dose has changed.")
            continue
        if worst is None or timing.days_early > worst[0].days_early:
            worst = (timing, med, fill)
    if worst is None:
        return []
    timing, _, fill = worst
    used = (case.as_of - fill.date_filled).days / fill.days_supply
    changed = _dose_changed(review, *worst[1:])
    very_early = schedule and used < policy.CONTROLLED_VERY_EARLY_FRACTION and not changed
    return [
        make_finding(
            FindingType.EARLY_REFILL,
            policy.CRITICAL if very_early else policy.EARLY_REFILL_SEVERITY,
            rx.ingredients,
            f"{rx.label} was filled {fill.date_filled} for {fill.days_supply} days, so "
            f"{timing.days_early} days should be left. Earliest refill: {timing.earliest_refill}."
            + (" The dose has changed, which may explain it." if changed else ""),
            timing.record_ids,
        )
    ]


def _schedule(review: Review) -> str | None:
    listed, written = review.rx.lookup.schedule, review.case.prescription.schedule
    if listed and written and listed != written:
        review.note("controlled", f"Written as Schedule {written}; the table says {listed}.")
    return listed or written


def _dose_changed(review: Review, med, fill) -> bool:
    """A new strength, or directions that use the old supply faster than planned."""
    ours, theirs = review.rx.lookup.stated_mg, med.lookup.stated_mg
    if ours and theirs and ours != theirs:
        return True
    steps = amounts(review.rx).steps
    daily = steps[0].daily_units if len(steps) == 1 else None
    if not counts_units(med) or (med.lookup.unit == "mL" and daily and fill.quantity < daily):
        return False  # "1" is an inhaler or a bottle, not a day's supply
    return daily is not None and daily > 1.25 * fill.quantity / fill.days_supply


def _add_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last))


def check_controlled(review: Review) -> list[Finding]:
    """Refill counts, prescription age, supply length and prescriber type."""
    rx, case = review.case.prescription, review.case
    schedule = _schedule(review)
    names, label = review.rx.ingredients, review.rx.label
    age_days = (case.as_of - rx.date_written).days
    review.audit.record(
        case.id, "check_controlled", schedule=schedule, age_days=age_days, refills=rx.refills
    )

    def controlled(severity, text, *records):
        records = records or ("policy:controlled-supply",)
        return make_finding(FindingType.CONTROLLED_SUBSTANCE, severity, names, text, records)

    if age_days < 0:
        text = f"The prescription is dated {rx.date_written}, after today ({case.as_of})."
        if schedule:
            return [controlled(policy.CONTROLLED_RULE_SEVERITY, text)]
        return [unverifiable(names, text, "policy:unreadable-prescription")]
    if not schedule:
        rule = policy_record("prescription-age-noncontrolled")
        if age_days > rule.data["max_age_days"]:
            return [
                unverifiable(
                    names,
                    f"The prescription is {age_days} days old.",
                    rule.id,
                )
            ]
        return []

    findings = []
    if schedule == "II":
        rule = policy_record("schedule-ii-refills")
        if rx.refills > rule.data["max_refills"]:
            findings.append(
                controlled(
                    policy.CONTROLLED_RULE_SEVERITY,
                    f"{label} is Schedule II, which cannot be refilled, but {rx.refills} "
                    "refill(s) are written.",
                    rule.id,
                )
            )
        rule = policy_record("prescription-age-schedule-ii")
        if age_days > rule.data["max_age_days"]:
            findings.append(
                controlled(
                    policy.CONTROLLED_RULE_SEVERITY,
                    f"This Schedule II prescription is {age_days} days old.",
                    rule.id,
                )
            )
    elif schedule in ("III", "IV"):
        rule = policy_record("schedule-iii-iv-refills")
        if rx.refills > rule.data["max_refills"]:
            findings.append(
                controlled(
                    policy.CONTROLLED_RULE_SEVERITY,
                    f"{label} is Schedule {schedule}: at most {rule.data['max_refills']} refills "
                    f"are allowed, but {rx.refills} are written.",
                    rule.id,
                )
            )
        if case.as_of > _add_months(rx.date_written, rule.data["max_age_months"]):
            findings.append(
                controlled(
                    policy.CONTROLLED_EXPIRED_SEVERITY,
                    f"This Schedule {schedule} prescription was written {rx.date_written}, more "
                    f"than {rule.data['max_age_months']} months ago, and cannot be filled.",
                    rule.id,
                )
            )
    if concern := _unusual(review):
        findings.append(controlled(policy.CONTROLLED_RULE_SEVERITY, concern))
    return findings


def _unusual(review: Review) -> str | None:
    """Supply length and prescriber type. Project policy only: not from a regulation."""
    label, specialty = (
        review.rx.label,
        (review.case.prescription.prescriber_specialty or "").lower(),
    )
    if policy.VETERINARY in specialty:
        return f"{label} is written for a person by a veterinary prescriber."
    steps = amounts(review.rx).steps
    if len(steps) != 1 or steps[0].daily_units is None:
        return None
    days = review.call(
        calc_days_supply, review.case.prescription.quantity, steps[0].daily_units, 1
    ).days_supply
    if days is None:
        return None
    if days > policy.CONTROLLED_MAX_DAYS:
        return f"The quantity of {label} lasts {days} days, which is long for a controlled drug."
    if any(s in specialty for s in policy.LIMITED_SPECIALTIES):
        if days > policy.LIMITED_SPECIALTY_MAX_DAYS:
            return f"A {days}-day supply of {label} is unusual from this specialty ({specialty})."
    return None
