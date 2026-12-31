"""Loads cases and answer keys separately so a key cannot travel with its case."""

from pathlib import Path
from typing import Any

from core.schemas import AnswerKey, CaseInput

BENCHMARK_DIR = Path(__file__).resolve().parent
# Code that decides what counts as safe or correct, so a pharmacist reviews it like a table.
REVIEWED_CODE = ("rules/policy.py", "benchmark/scorer.py")

# Case numbers in each development set. "hard" was written blind to the rules, to give the
# Claude agent a baseline that tidy cases could not.
CASE_SETS = {"basic": range(1, 21), "hard": range(21, 61)}


def in_set(case_id: str, case_set: str | None) -> bool:
    return case_set is None or int(case_id.removeprefix("case-")) in CASE_SETS[case_set]


def load_cases(directory: Path = BENCHMARK_DIR / "cases") -> list[CaseInput]:
    cases = [CaseInput.model_validate_json(p.read_text()) for p in sorted(directory.glob("*.json"))]
    _check_names([c.id for c in cases], directory)
    return cases


def load_keys(directory: Path = BENCHMARK_DIR / "keys") -> dict[str, AnswerKey]:
    keys = [AnswerKey.model_validate_json(p.read_text()) for p in sorted(directory.glob("*.json"))]
    _check_names([k.case_id for k in keys], directory)
    return {k.case_id: k for k in keys}


def load_code(root: Path = BENCHMARK_DIR.parent) -> dict[str, dict[str, Any]]:
    """Review item ID -> content for each reviewed source file that exists."""
    return {
        f"code:{name}": {"source": (root / name).read_text(encoding="utf-8")}
        for name in REVIEWED_CODE
        if (root / name).exists()
    }


def _check_names(ids: list[str], directory: Path) -> None:
    names = [p.stem for p in sorted(directory.glob("*.json"))]
    if ids != names:
        raise ValueError(f"file names in {directory} must match the IDs inside them")
