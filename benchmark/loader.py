"""Loads cases and answer keys separately so a key cannot travel with its case."""

from pathlib import Path

from core.schemas import AnswerKey, CaseInput

BENCHMARK_DIR = Path(__file__).resolve().parent


def load_cases(directory: Path = BENCHMARK_DIR / "cases") -> list[CaseInput]:
    cases = [CaseInput.model_validate_json(p.read_text()) for p in sorted(directory.glob("*.json"))]
    _check_names([c.id for c in cases], directory)
    return cases


def load_keys(directory: Path = BENCHMARK_DIR / "keys") -> dict[str, AnswerKey]:
    keys = [AnswerKey.model_validate_json(p.read_text()) for p in sorted(directory.glob("*.json"))]
    _check_names([k.case_id for k in keys], directory)
    return {k.case_id: k for k in keys}


def _check_names(ids: list[str], directory: Path) -> None:
    names = [p.stem for p in sorted(directory.glob("*.json"))]
    if ids != names:
        raise ValueError(f"file names in {directory} must match the IDs inside them")
