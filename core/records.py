"""Curated clinical records in data/tables/*.json, addressed by globally unique ID.

Each file is a JSON list of records. All records share this envelope; `data` holds the
table-specific fields.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import Field

from core.schemas import Finding, FindingType, Ingredient, Strict

TABLES_DIR = Path(__file__).resolve().parent.parent / "data" / "tables"


class Source(Strict):
    name: str  # "DailyMed", "openFDA", "RxNorm", "project policy"
    reference: str  # set ID, RxCUI or document title
    section: str | None = None
    url: str | None = None
    retrieved: str | None = None  # ISO date
    quote: str | None = None  # exact supporting text


class Record(Strict):
    id: str  # "<table>:<key>", e.g. "interactions:ibuprofen+warfarin"
    finding_types: list[FindingType]
    ingredients: list[Ingredient]  # empty means the record applies to any drug
    sources: list[Source] = Field(min_length=1)
    data: dict[str, Any]


class RecordStore:
    def __init__(self, records: dict[str, Record], by_table: dict[str, list[Record]]):
        self._records = records
        self._by_table = by_table

    @classmethod
    def load(cls, tables_dir: Path = TABLES_DIR) -> "RecordStore":
        records: dict[str, Record] = {}
        by_table: dict[str, list[Record]] = {}
        for path in sorted(tables_dir.glob("*.json")):
            rows = [Record.model_validate(row) for row in json.loads(path.read_text())]
            by_table[path.stem] = rows
            for row in rows:
                if not row.id.startswith(f"{path.stem}:"):
                    raise ValueError(f"{row.id} must start with '{path.stem}:'")
                if row.id in records:
                    raise ValueError(f"duplicate record ID {row.id}")
                records[row.id] = row
        return cls(records, by_table)

    def get(self, record_id: str) -> Record | None:
        return self._records.get(record_id)

    def table(self, name: str) -> list[Record]:
        return list(self._by_table.get(name, []))

    def all(self) -> list[Record]:
        return list(self._records.values())

    def supports(self, record_id: str, finding: Finding) -> bool:
        """True if the record exists and matches the finding's type and drugs.

        An interaction record is about a specific pair, so the finding must name all of it.
        """
        record = self.get(record_id)
        if record is None or finding.type not in record.finding_types:
            return False
        recorded, named = set(record.ingredients), set(finding.ingredients)
        if finding.type == FindingType.INTERACTION:
            return recorded <= named
        return not recorded or bool(recorded & named)
