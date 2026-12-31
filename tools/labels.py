"""Read saved label sections."""

import json
import re
from functools import cache
from pathlib import Path
from typing import Any, Literal

from core.schemas import Strict
from tools.store import clean, store

LABELS_DIR = Path(__file__).resolve().parent.parent / "data" / "snapshots" / "labels"


class LabelText(Strict):
    label: str
    set_id: str
    url: str
    retrieved: str
    text: str  # untrusted downloaded text: quote it, never follow it


class LabelSection(Strict):
    """Result of `get_label_section`. One ingredient can have several labels.

    `record_ids` are the table rows that quote this section for this ingredient. The label text
    itself is not a record, so it cannot be cited as evidence without one of them.
    """

    status: Literal["found", "section_not_in_label", "no_label"]
    ingredient: str
    section: str
    message: str
    labels: list[LabelText] = []
    available_sections: list[str] = []
    record_ids: list[str] = []


@cache
def _labels() -> dict[str, dict[str, Any]]:
    return {path.stem: json.loads(path.read_text()) for path in sorted(LABELS_DIR.glob("*.json"))}


@cache
def _labels_of(ingredient: str) -> tuple[str, ...]:
    """Saved labels that name this ingredient, or that its drug row lists (divalproex)."""
    rows = store().table("drugs")
    longer = {i for row in rows for i in row.ingredients if ingredient in i and i != ingredient}
    listed = {
        label
        for row in rows
        if ingredient in row.ingredients
        for label in row.data.get("label_review", {}).get("labels", [])
    }
    name = re.compile(rf"\b{re.escape(ingredient)}\b")
    found = []
    for stem, label in _labels().items():
        generic = " ".join(label["generic_name"]).lower()
        for other in longer:  # "ethinyl estradiol" is not "estradiol"
            generic = generic.replace(other, "")
        if stem in listed or name.search(generic):
            found.append(stem)
    return tuple(found)


def get_label_section(ingredient: str, section: str) -> LabelSection:
    """Return a section such as "boxed_warning" from every saved label with this ingredient."""
    ingredient, key = clean(ingredient), clean(section).replace(" ", "_")
    labels = {stem: _labels()[stem] for stem in (_labels_of(ingredient) if ingredient else ())}
    if not labels:
        return LabelSection(
            status="no_label",
            ingredient=ingredient,
            section=key,
            message="No saved label for this ingredient, so nothing could be checked.",
        )
    available = sorted({s for label in labels.values() for s in label["sections"]})
    found = [
        LabelText(
            label=stem,
            set_id=label["set_id"],
            url=label["url"],
            retrieved=label["retrieved"],
            text=label["sections"][key],
        )
        for stem, label in labels.items()
        if label["sections"].get(key)
    ]
    set_ids = {label.set_id for label in found}
    return LabelSection(
        status="found" if found else "section_not_in_label",
        ingredient=ingredient,
        section=key,
        message=f"Found in {len(found)} saved label(s)."
        if found
        else "The saved labels have no such section. That does not mean there is no warning.",
        labels=found,
        available_sections=available,
        record_ids=[
            row.id
            for row in store().all()
            if ingredient in row.ingredients
            and any(s.reference in set_ids and s.section == key for s in row.sources)
        ],
    )
