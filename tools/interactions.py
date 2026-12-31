"""Look up curated drug interactions."""

from collections.abc import Iterable
from typing import Literal

from core.schemas import Severity, Strict
from tools.store import clean, known_ingredients, store

CAVEAT = (
    "The table holds only a limited set of high-severity pairs. "
    "No match does not mean there is no interaction."
)


class Interaction(Strict):
    record_id: str
    pair: list[str]
    severity: Severity
    effect: str
    management: str
    review_note: str | None = None


class InteractionCheck(Strict):
    """Result of `check_interactions`.

    - interaction_found: at least one pair matched. `not_covered` may still list drugs that
      could not be checked.
    - none_found: every ingredient is in the tables and no pair matched. Always read `caveat`.
    - could_not_check: no pair matched, but some ingredients are unknown to the tables, or no
      ingredients were given. This is not a pass.
    - nothing_to_compare: there were no other drugs to check against.
    """

    status: Literal["interaction_found", "none_found", "could_not_check", "nothing_to_compare"]
    interactions: list[Interaction] = []
    not_covered: list[str] = []
    caveat: str = CAVEAT
    record_ids: list[str] = []


def check_interactions(
    ingredients: Iterable[str], other_ingredients: Iterable[str]
) -> InteractionCheck:
    """Check each of `ingredients` against each of `other_ingredients`, most severe first.

    Use generic ingredient names, as returned by `lookup_drug`. Pairs within one list are not
    compared, and the same ingredient on both sides is a duplication, not an interaction.
    """
    new = {clean(i) for i in ingredients} - {""}
    others = {clean(i) for i in other_ingredients} - {""}
    if not new:
        return InteractionCheck(status="could_not_check")
    not_covered = sorted((new | others) - known_ingredients())
    if not others:
        status = "could_not_check" if not_covered else "nothing_to_compare"
        return InteractionCheck(status=status, not_covered=not_covered)

    found = []
    for row in store().table("interactions"):
        a, b = row.data["pair"]
        if (a in new and b in others) or (b in new and a in others):
            fields = ("pair", "severity", "effect", "management", "review_note")
            found.append(Interaction(record_id=row.id, **{f: row.data.get(f) for f in fields}))
    order = list(Severity)
    found.sort(key=lambda hit: (order.index(hit.severity), hit.record_id))
    return InteractionCheck(
        status="interaction_found" if found else "could_not_check" if not_covered else "none_found",
        interactions=found,
        not_covered=not_covered,
        record_ids=[hit.record_id for hit in found],
    )
