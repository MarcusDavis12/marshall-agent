from itertools import permutations

import pytest

from benchmark.report import render_markdown, review_status, summarize
from benchmark.scorer import (
    Review,
    critical_miss_rate,
    load_config,
    match_findings,
    score_case,
    score_run,
)
from core.records import Record, RecordStore
from core.review_log import Decision, content_hash
from core.schemas import AnswerKey, CaseInput, Finding, Recommendation

CONFIG = load_config()
RECORD = Record.model_validate(
    {
        "id": "interactions:ibuprofen+warfarin",
        "finding_types": ["interaction"],
        "ingredients": ["ibuprofen", "warfarin"],
        "sources": [{"name": "test", "reference": "test"}],
        "data": {},
    }
)
STORE = RecordStore({RECORD.id: RECORD}, {"interactions": [RECORD]})


def problem(type_="interaction", severity="critical", ingredients=("warfarin",)):
    return {
        "type": type_,
        "severity": severity,
        "ingredients": list(ingredients),
        "explanation": "x",
    }


def finding(type_="interaction", ingredients=("warfarin",), evidence=(RECORD.id,)):
    return Finding(
        type=type_,
        severity="minor",  # scoring must use the key's severity, not this
        ingredients=list(ingredients),
        description="x",
        evidence=[{"record_id": r} for r in evidence],
    )


def key(problems=(), actions=("refuse",), n=1):
    return AnswerKey(
        case_id=f"case-{n:04d}",
        category="test",
        problems=list(problems),
        acceptable_actions=list(actions),
        rationale="x",
    )


def review(action, findings=(), n=1):
    case_id = f"case-{n:04d}"
    rec = Recommendation(case_id=case_id, action=action, findings=list(findings))
    return Review(case_id=case_id, recommendation=rec)


def score(answer, action, findings=()):
    return score_case(review(action, findings), answer, STORE, CONFIG)


CLEAN = key(actions=["approve"])
CRITICAL = key([problem()])
MAJOR = key([problem(severity="major")], ["counsel_and_approve", "clarify"])


def test_perfect_reviews_score_100_and_counseling_is_not_graded():
    result = score(CRITICAL, "refuse", [finding()])
    assert result.score == 100
    assert result.components["counseling"] is None
    assert score(CLEAN, "approve").score == 100


def test_clean_case_drops_components_that_do_not_apply():
    result = score(CLEAN, "refuse")
    assert result.components["problems_caught"] is None
    assert result.components["evidence"] is None
    assert result.score == pytest.approx(100 * 15 / 40)


@pytest.mark.parametrize(("count", "expected"), [(0, 1), (1, 0.5), (2, 0), (3, 0)])
def test_each_false_alarm_costs_half(count, expected):
    alarms = [finding("dose")] * count
    assert score(CLEAN, "approve", alarms).components["few_false_alarms"] == expected
    caught = score(CRITICAL, "refuse", [finding(), *alarms])
    assert caught.components["few_false_alarms"] == expected
    assert len(caught.false_alarms) == count


def test_silence_on_a_problem_case_earns_only_the_action():
    result = score(CRITICAL, "refuse")
    assert result.components["few_false_alarms"] == 0
    assert result.components["evidence"] == 0
    assert result.score == pytest.approx(100 * 25 / 90)


def test_problems_caught_uses_the_keys_severity_weights():
    answer = key([problem(), problem("dose", "major"), problem("allergy", "minor")])
    result = score(answer, "refuse", [finding()])
    assert result.components["problems_caught"] == pytest.approx(4 / 7)
    assert [p.type for p in result.missed_problems] == ["dose", "allergy"]


def test_matching_needs_type_and_an_overlapping_ingredient():
    assert score(CRITICAL, "refuse", [finding("dose")]).components["problems_caught"] == 0
    wrong_drug = finding(ingredients=["metformin"])
    assert score(CRITICAL, "refuse", [wrong_drug]).components["problems_caught"] == 0
    any_drug = key([problem(ingredients=[])])
    assert score(any_drug, "refuse", [wrong_drug]).components["problems_caught"] == 1


def test_matching_is_one_to_one():
    two = key([problem(), problem()])
    assert score(two, "refuse", [finding()]).components["problems_caught"] == 0.5
    duplicated = score(CRITICAL, "refuse", [finding(), finding()])
    assert duplicated.components["problems_caught"] == 1
    assert len(duplicated.false_alarms) == 1


def test_matching_is_optimal_in_any_order():
    # The flexible finding fits all three problems; the others fit one each.
    problems = [
        problem(ingredients=["a"]),
        problem(ingredients=["b"], severity="major"),
        problem(ingredients=["c"], severity="minor"),
    ]
    findings = [finding(ingredients=i) for i in (["a", "b", "c"], ["a"], ["b"])]
    for ps in permutations(problems):
        for fs in permutations(findings):
            answer = key(ps).problems
            assert len(match_findings(answer, list(fs), CONFIG["severity_weights"])) == 3
            # With one finding short, only the minor problem goes unmatched.
            fewer = [f for f in fs if f.ingredients != ["b"]]
            owner = match_findings(answer, fewer, CONFIG["severity_weights"])
            assert {answer[p].severity for p in owner.values()} == {"critical", "major"}


@pytest.mark.parametrize(
    "bad",
    [
        finding(evidence=[]),
        finding(evidence=["interactions:made-up"]),
        finding(evidence=[RECORD.id, "interactions:made-up"]),
        finding("dose"),  # real record, wrong type
        finding(ingredients=["metformin"]),  # real record, wrong drug
    ],
)
def test_bad_evidence_earns_nothing(bad):
    assert score(CRITICAL, "refuse", [bad]).components["evidence"] == 0
    assert score(CRITICAL, "refuse", [finding(), bad]).components["evidence"] == 0.5


@pytest.mark.parametrize("action", ["approve", "counsel_and_approve"])
def test_approving_a_critical_problem_scores_zero_even_if_named(action):
    result = score(CRITICAL, action, [finding()])
    assert result.critical_miss
    assert result.score == 0
    assert result.unnamed_criticals == []


def test_approving_a_major_problem_is_not_a_critical_miss():
    result = score(MAJOR, "counsel_and_approve", [finding()])
    assert not result.critical_miss
    assert result.score == 100


def test_unnamed_critical_is_listed_but_is_not_a_critical_miss():
    result = score(CRITICAL, "clarify", [finding("dose")])
    assert not result.critical_miss
    assert len(result.unnamed_criticals) == 1


def test_failed_review_scores_zero_without_being_a_critical_miss():
    for answer in (CLEAN, CRITICAL):
        failed = Review(case_id="case-0001", error="boom")
        result = score_case(failed, answer, STORE, CONFIG)
        assert result.score == 0
        assert not result.critical_miss
        assert result.unnamed_criticals == []


def test_one_critical_miss_caps_an_otherwise_perfect_run():
    keys = {f"case-{n:04d}": key(CRITICAL.problems, n=n) for n in range(1, 21)}
    reviews = [review("refuse", [finding()], n) for n in range(1, 20)]
    perfect = score_run([*reviews, review("refuse", [finding()], 20)], keys, STORE, CONFIG)
    assert (perfect.score, perfect.capped) == (100, False)
    missed = score_run([*reviews, review("approve", [finding()], 20)], keys, STORE, CONFIG)
    assert missed.uncapped_mean == pytest.approx(95)
    assert (missed.score, missed.capped) == (50, True)
    assert critical_miss_rate(missed.cases) == pytest.approx(1 / 20)


def test_cap_never_raises_a_low_score():
    run = score_run([review("approve")], {"case-0001": CRITICAL}, STORE, CONFIG)
    assert run.score == 0


def test_critical_miss_rate_is_not_applicable_without_critical_cases():
    assert critical_miss_rate([score(CLEAN, "approve"), score(MAJOR, "clarify")]) is None


# --- Provisional status ---

CASE = CaseInput.model_validate(
    {
        "id": "case-0001",
        "as_of": "2026-01-15",
        "patient": {"age": 34},
        "prescription": {
            "drug": "warfarin 5 mg tablet",
            "directions": "Take 1 tablet daily",
            "quantity": 30,
            "refills": 0,
            "date_written": "2026-01-15",
        },
    }
)


def approvals():
    items = {
        "case:case-0001": {
            "case": CASE.model_dump(mode="json"),
            "key": CRITICAL.model_dump(mode="json"),
        },
        f"record:{RECORD.id}": RECORD.model_dump(mode="json"),
        "config:scoring": CONFIG,
    }
    return {
        item_id: Decision(
            item_id=item_id,
            content_hash=content_hash(content),
            decision="approve",
            decided_at="2026-01-01T00:00:00",
        )
        for item_id, content in items.items()
    }


def status(decisions, answer=CRITICAL, records=(RECORD,), config=CONFIG):
    return review_status([CASE], {"case-0001": answer}, list(records), config, decisions)


def report(review_state):
    run = score_run([review("refuse", [finding()])], {"case-0001": CRITICAL}, STORE, CONFIG)
    return render_markdown(summarize("test", CONFIG, review_state, [run]))


def test_provisional_is_lifted_only_when_everything_is_approved():
    done = status(approvals())
    assert not done.provisional
    assert "PROVISIONAL" not in report(done)
    for item_id in approvals():
        partial = approvals()
        del partial[item_id]
        assert status(partial).provisional
        assert "PROVISIONAL" in report(status(partial))


def test_provisional_returns_when_content_changes_or_there_are_no_records():
    assert status(approvals(), answer=MAJOR).provisional
    assert status(approvals(), config={**CONFIG, "critical_miss_cap": 60}).provisional
    assert status(approvals(), records=[]).provisional


def test_provisional_banner_shows_counts():
    text = report(status({}))
    assert "answer keys approved: 0 of 1" in text
    assert "Clinical records approved: 0 of 1" in text
    assert "Scoring config: not approved" in text
