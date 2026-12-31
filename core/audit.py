"""Append-only JSONL audit log, so a run can be replayed step by step."""

import json
from pathlib import Path
from typing import Any


class AuditLog:
    """With no path, events are kept in memory only."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.events: list[dict[str, Any]] = []

    def record(self, case_id: str, step: str, **details: Any) -> None:
        event = {"seq": len(self.events), "case_id": case_id, "step": step, **details}
        line = json.dumps(event, default=str)
        self.events.append(json.loads(line))
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as f:
                f.write(line + "\n")
