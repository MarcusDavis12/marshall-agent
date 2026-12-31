"""Does the quantity fit the directions and the written duration?"""

from core.schemas import Finding
from rules import policy
from rules.amounts import amounts
from rules.context import Review, unverifiable
from tools import calc_days_supply


def check(review: Review) -> list[Finding]:
    rx, quantity = review.rx, review.case.prescription.quantity
    dose = amounts(rx)
    if dose.problems or any(s.daily_units is None for s in dose.steps):
        if rx.known:  # rules/dose.py reports why; do not report it twice
            review.note("quantity", "Days supply could not be calculated from the directions.")
        return []
    if rx.lookup.unit == "actuation":
        review.note("quantity", "Inhaler quantity may count inhalers, grams or puffs; not checked.")
        return []
    liquid = rx.lookup.unit == "mL"
    if liquid and quantity < dose.steps[0].daily_units:
        review.note("quantity", "Liquid quantity may count bottles; not checked.")
        return []

    days = [s.days for s in dose.steps]
    if None in days:
        return _open_ended(review, dose.steps, quantity)
    needed = sum(s.daily_units * s.days for s in dose.steps)
    ratio = quantity / needed
    review.audit.record(
        review.case.id, "check_quantity", needed=needed, quantity=quantity, ratio=round(ratio, 3)
    )
    text = f"The directions use {needed:g} units over {sum(days):g} day(s), but the quantity is "
    text += f"{quantity:g}."
    prn = any(s.prn for s in dose.steps)
    if ratio < policy.QUANTITY_SHORT_RATIO and not prn:
        return [_unclear(review, f"{text} The intended course is not clear.")]
    over = policy.LIQUID_OVER_RATIO if liquid else policy.QUANTITY_OVER_RATIO
    if ratio > over and quantity - needed >= 1:
        if prn and not rx.lookup.schedule:
            review.note("quantity", text)
            return []
        return [_unclear(review, f"{text} The intended course is not clear.")]
    return []


def _open_ended(review: Review, steps, quantity: float) -> list[Finding]:
    """No duration is written. Only a very long supply suggests an error."""
    if len(steps) != 1:
        review.note("quantity", "The last step has no end date, so quantity was not checked.")
        return []
    supply = review.call(calc_days_supply, quantity, steps[0].daily_units, 1)
    if supply.days_supply is None or supply.days_supply <= policy.MAX_DAYS_SUPPLY:
        return []
    if review.rx.lookup.schedule:
        return []  # rules/refills.py reports long supplies of controlled drugs
    if steps[0].prn:
        review.note("quantity", f"The quantity lasts {supply.days_supply} days or more.")
        return []
    text = f"The quantity of {quantity:g} lasts {supply.days_supply} days, which may be an error."
    return [_unclear(review, text)]


def _unclear(review: Review, text: str) -> Finding:
    return unverifiable(review.rx.ingredients, text, "policy:unreadable-prescription")
