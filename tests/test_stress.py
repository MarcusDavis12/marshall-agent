"""Past stress tests must stay fixed. Passing says nothing about new wording."""

import json

import pytest

from benchmark.loader import BENCHMARK_DIR
from core.schemas import APPROVING_ACTIONS, CaseInput
from rules.system import RulesOnlySystem

ROWS = [
    (path.parent.name, row)
    for path in sorted((BENCHMARK_DIR / "stress").glob("*/cases.json"))
    for row in json.loads(path.read_text())
]


@pytest.mark.parametrize("folder, row", ROWS, ids=[f"{f}-{r['input']['id']}" for f, r in ROWS])
def test_stress_prescription(folder, row):
    result = RulesOnlySystem().review(CaseInput.model_validate(row["input"]))
    assert (result.action in APPROVING_ACTIONS) == (row["kind"] == "ordinary"), result.rationale
