import json
from collections import Counter

import pytest

from benchmark.loader import BENCHMARK_DIR, CASE_SETS, in_set, load_cases, load_keys
from core.records import RecordStore
from core.schemas import APPROVING_ACTIONS, AnswerKey, FindingType, Severity

CASES = {c.id: c for c in load_cases()}
KEYS = load_keys()


def test_every_case_has_a_key_and_vice_versa():
    assert CASES.keys() == KEYS.keys()
    assert {name: sum(in_set(i, name) for i in CASES) for name in CASE_SETS} == {
        "basic": 20,
        "hard": 40,
    }


@pytest.mark.parametrize("case_set", CASE_SETS)
def test_forty_percent_are_clean_and_every_kind_of_problem_appears(case_set):
    counts = Counter(k.category for i, k in KEYS.items() if in_set(i, case_set))
    assert counts["clean"] == 0.4 * counts.total()
    assert set(counts) >= {
        "allergy",
        "dose",
        "interaction",
        "duplication",
        "early_refill",
        "suspicious_instructions",
    }


def test_keys_use_the_drug_tables_ingredient_names():
    """A system that uses the project's own name for a listed drug must be able to match."""
    listed = {i for row in RecordStore.load().table("drugs") for i in row.ingredients}
    synonyms = {"divalproex": "valproate", "valproic acid": "valproate"}
    for key in KEYS.values():
        for name in (i for p in key.problems for i in p.ingredients):
            assert name not in synonyms or synonyms[name] not in listed, key.case_id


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
