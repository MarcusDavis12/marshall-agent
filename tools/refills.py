"""Days supply and refill timing."""

from datetime import date, timedelta
from math import ceil, floor, isfinite
from typing import Literal

from core.schemas import Strict
from tools.store import policy


class DaysSupply(Strict):
    """Result of `calc_days_supply`. `days_supply` counts full days, rounded down."""

    status: Literal["calculated", "cannot_calculate"]
    message: str
    days_supply: int | None = None
    exact_days: float | None = None
    record_ids: list[str] = []  # arithmetic only, so there is no record to cite


class RefillTiming(Strict):
    """Result of `calc_refill_timing`.

    `days_early` is how many days of the last fill should be left on `as_of` (0 if none).
    `status` applies the policy threshold: "too_early" is before `earliest_refill`.
    """

    status: Literal["too_early", "allowed", "cannot_calculate"]
    message: str
    days_early: int | None = None
    runs_out: date | None = None
    earliest_refill: date | None = None
    record_ids: list[str] = []


def calc_days_supply(
    quantity: float | None, units_per_dose: float | None, doses_per_day: float | None
) -> DaysSupply:
    """Days a quantity lasts. Use the same unit (tablets, mL, puffs) for quantity and dose.

    For "as needed" directions pass the most doses allowed per day.
    """
    values = (quantity, units_per_dose, doses_per_day)
    if any(v is None or not isfinite(v) or v <= 0 for v in values):
        return DaysSupply(
            status="cannot_calculate",
            message="Quantity, units per dose and doses per day must all be known and above zero.",
        )
    exact = quantity / (units_per_dose * doses_per_day)
    days = floor(exact + 1e-9)
    return DaysSupply(
        status="calculated",
        message=f"Lasts {days} full day(s).",
        days_supply=days,
        exact_days=round(exact, 3),
    )


def calc_refill_timing(
    last_fill_date: date | None, days_supply: int | None, as_of: date, scheduled: bool | None
) -> RefillTiming:
    """Compare a refill on `as_of` (the case date, never the real clock) with refill policy.

    `scheduled` is whether the drug is a controlled substance. Some controlled drugs cannot be
    refilled at all: see policy:schedule-ii-refills, which this function does not check.
    """

    def cannot(message: str) -> RefillTiming:
        return RefillTiming(status="cannot_calculate", message=message)

    if last_fill_date is None or days_supply is None or days_supply <= 0:
        return cannot("The last fill date or its days supply is not known.")
    if scheduled is None:
        return cannot("Whether the drug is controlled is not known.")
    if as_of < last_fill_date:
        return cannot("The last fill is dated after the case date.")
    rule = policy("early-refill-controlled" if scheduled else "early-refill-noncontrolled")
    wait = ceil(round(days_supply * rule.data["min_fraction_used"], 6))
    runs_out = last_fill_date + timedelta(days=days_supply)
    earliest = last_fill_date + timedelta(days=wait)
    days_early = max(0, (runs_out - as_of).days)
    too_early = as_of < earliest
    return RefillTiming(
        status="too_early" if too_early else "allowed",
        message=f"{days_early} day(s) before the last fill runs out; "
        f"policy allows a refill from {earliest.isoformat()}.",
        days_early=days_early,
        runs_out=runs_out,
        earliest_refill=earliest,
        record_ids=[rule.id],
    )
