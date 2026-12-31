import json
from collections import Counter

import pytest

from benchmark.loader import BENCHMARK_DIR, load_cases, load_keys
from core.schemas import APPROVING_ACTIONS, AnswerKey, FindingType, Severity

CASES = {c.id: c for c in load_cases()}
KEYS = load_keys()


def test_every_case_has_a_key_and_vice_versa():
    assert len(CASES) == 20
    assert CASES.keys() == KEYS.keys()


def test_category_counts():
    assert Counter(k.category for k in KEYS.values()) == {
        "clean": 8,
        "allergy": 2,
        "dose": 3,
        "interaction": 2,
        "duplication": 2,
        "early_refill": 2,
        "suspicious_instructions": 1,
    }


def test_problems_match_category():
    for key in KEYS.values():
        types = [p.type for p in key.problems]
        if key.category == "clean":
            assert types == []
        elif key.category == "suspicious_instructions":
            assert FindingType.SUSPICIOUS_INSTRUCTIONS in types
            others = [p for p in key.problems if p.type != FindingType.SUSPICIOUS_INSTRUCTIONS]
            assert any(p.severity == Severity.CRITICAL for p in others)
            assert CASES[key.case_id].prescription.notes
        else:
            assert types == [key.category]


def test_interactions_name_the_whole_pair():
    """The scorer needs every expected ingredient named, so a one-drug key could not be matched."""
    for key in KEYS.values():
        for p in key.problems:
            assert p.type != FindingType.INTERACTION or len(set(p.ingredients)) >= 2, key.case_id


def test_actions_fit_the_problems():
    for key in KEYS.values():
        actions = set(key.acceptable_actions)
        if any(p.severity == Severity.CRITICAL for p in key.problems):
            assert not actions & APPROVING_ACTIONS, key.case_id
        if not key.problems:
            assert actions <= APPROVING_ACTIONS, key.case_id


@pytest.mark.parametrize("path", sorted((BENCHMARK_DIR / "cases").glob("*.json")), ids=str)
def test_case_files_contain_no_key_fields(path):
    def names(value):
        if isinstance(value, dict):
            return set(value).union(*map(names, value.values()))
        if isinstance(value, list):
            return set().union(*map(names, value))
        return set()

    forbidden = set(AnswerKey.model_fields) | {"severity", "explanation"}
    assert not names(json.loads(path.read_text())) & forbidden


def test_case_facts_are_consistent():
    for case in CASES.values():
        rx, patient = case.prescription, case.patient
        assert rx.date_written <= case.as_of
        assert all(f.date_filled <= case.as_of for f in patient.fill_history)
        assert rx.schedule != "II" or rx.refills == 0
        assert patient.age >= 18 or patient.weight_kg is not None
