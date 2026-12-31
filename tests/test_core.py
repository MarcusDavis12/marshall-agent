import json

import pytest
from pydantic import ValidationError

from core.audit import AuditLog
from core.records import RecordStore
from core.review_log import Decision, content_hash, is_approved
from core.schemas import CaseInput, Finding

CASE = {
    "id": "case-0001",
    "as_of": "2026-01-15",
    "patient": {"age": 34},
    "prescription": {
        "drug": "amoxicillin 500 mg capsule",
        "directions": "Take 1 capsule by mouth three times daily for 10 days",
        "quantity": 30,
        "refills": 0,
        "date_written": "2026-01-15",
    },
}


def finding(ingredients, type_="interaction"):
    return Finding(type=type_, severity="critical", ingredients=ingredients, description="x")


def test_case_rejects_answer_key_and_revealing_id():
    assert CaseInput.model_validate(CASE).prescription.quantity == 30
    with pytest.raises(ValidationError):
        CaseInput.model_validate({**CASE, "answer_key": {}})
    with pytest.raises(ValidationError):
        CaseInput.model_validate({**CASE, "id": "allergy-001"})


def test_record_store_supports_only_matching_findings(tmp_path):
    row = {
        "id": "interactions:ibuprofen+warfarin",
        "finding_types": ["interaction"],
        "ingredients": ["ibuprofen", "warfarin"],
        "sources": [{"name": "test", "reference": "test"}],
        "data": {},
    }
    (tmp_path / "interactions.json").write_text(json.dumps([row]))
    store = RecordStore.load(tmp_path)
    assert store.supports(row["id"], finding(["Warfarin", "ibuprofen"]))
    assert not store.supports(row["id"], finding(["warfarin"]))  # half of the pair
    assert not store.supports(row["id"], finding(["warfarin", "aspirin"]))
    assert not store.supports(row["id"], finding(["metformin"]))
    assert not store.supports(row["id"], finding(["warfarin"], "dose"))
    assert not store.supports("interactions:missing", finding(["warfarin"]))


def test_approval_lapses_when_content_changes():
    decision = Decision(
        item_id="a",
        content_hash=content_hash({"x": 1, "y": 2}),
        decision="approve",
        decided_at="2026-01-01T00:00:00",
    )
    assert is_approved("a", {"y": 2, "x": 1}, {"a": decision})
    assert not is_approved("a", {"x": 1, "y": 3}, {"a": decision})


def test_audit_log_writes_jsonl(tmp_path):
    log = AuditLog(tmp_path / "runs" / "audit.jsonl")
    log.record("case-0001", "check_dose", ok=True)
    assert json.loads(log.path.read_text()) == log.events[0]
