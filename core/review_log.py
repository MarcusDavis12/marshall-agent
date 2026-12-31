"""Pharmacist review decisions, tied to a hash of the exact content reviewed.

Editing an item after approval changes its hash, so the approval stops counting.
Only benchmark/review.py, run interactively by the pharmacist, may append decisions.
"""

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from core.schemas import Strict

LOG_PATH = Path(__file__).resolve().parent.parent / "review" / "decisions.jsonl"


class Decision(Strict):
    item_id: str
    content_hash: str
    decision: Literal["approve", "change", "reject"]
    comment: str = ""
    decided_at: datetime


def content_hash(content: Any) -> str:
    """Hash JSON-serializable content independent of key order."""
    text = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def load_decisions(path: Path = LOG_PATH) -> dict[str, Decision]:
    """Latest decision per item."""
    if not path.exists():
        return {}
    lines = [line for line in path.read_text().splitlines() if line.strip()]
    return {d.item_id: d for d in map(Decision.model_validate_json, lines)}


def is_approved(item_id: str, content: Any, decisions: dict[str, Decision]) -> bool:
    decision = decisions.get(item_id)
    return (
        decision is not None
        and decision.decision == "approve"
        and decision.content_hash == content_hash(content)
    )
