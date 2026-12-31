import random
from itertools import permutations

import pytest

from benchmark.loader import load_code
from benchmark.report import render_markdown, review_status, summarize
from benchmark.scorer import (
    Review,
    critical_miss_rate,
    critical_not_reviewed,
    load_config,
    match_findings,
    score_case,
    score_run,
)
from core.records import Record, RecordStore
from core.review_log import Decision, content_hash
from core.schemas import AnswerKey, CaseInput, Finding, Recommendation

CONFIG = load_config()


def record(record_id, types, ingredients, classes=()):
    return Record(
        id=record_id,
        finding_types=types,
        ingredients=ingredients,
        sources=[{"name": "test", "reference": "test"}],
        data={"classes_by_ingredient": {i: list(classes) for i in ingredients}},
    )


RECORD = record("interactions:ibuprofen+warfarin", ["interaction"], ["ibuprofen", "warfarin"])
INTERACTIONS = [
    RECORD,
    record("interactions:aspirin+warfarin", ["interaction"], ["aspirin", "warfarin"]),
]
DRUGS = [
    record("drugs:ibuprofen", ["duplication"], ["ibuprofen"], ["NSAID"]),
    record("drugs:naproxen", ["duplication"], ["naproxen"], ["NSAID"]),
    record("drugs:bactrim", ["allergy"], ["sulfamethoxazole", "trimethoprim"]),
    record("drugs:norco", ["allergy"], ["hydrocodone", "acetaminophen"]),
]
STORE = RecordStore(
    {r.id: r for r in [*INTERACTIONS, *DRUGS]}, {"interactions": INTERACTIONS, "drugs": DRUGS}
)
CODE = load_code()


def problem(type_="interaction", severity="critical", ingredients=("ibuprofen", "warfarin")):
    return {
        "type": type_,
        "severity": severity,
        "ingredients": list(ingredients),
        "explanation": "x",
    }


def finding(type_="interaction", ingredients=("ibuprofen", "warfarin"), evidence=(RECORD.id,)):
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


def catches(expected, *findings):
    return score(key([expected]), "refuse", findings).components["problems_caught"] == 1


def test_interactions_must_name_the_whole_pair_and_nothing_else():
    expected = problem(ingredients=["clarithromycin", "simvastatin"])
    assert catches(expected, finding(ingredients=["simvastatin", "clarithromycin"]))
    assert not catches(expected, finding("dose", ["clarithromycin", "simvastatin"]))
    assert not catches(expected, finding(ingredients=["clarithromycin", "lisinopril"]))
    assert not catches(expected, finding(ingredients=["clarithromycin"]))
    assert not catches(
        expected, finding(ingredients=["clarithromycin", "simvastatin", "lisinopril"])
    )


def test_other_types_need_an_overlap_and_no_unrelated_ingredient():
    expected = problem("contraindication", ingredients=["ibuprofen", "naproxen"])
    assert catches(expected, finding("contraindication", ["ibuprofen"]))
    assert not catches(expected, finding("contraindication", []))
    assert not catches(expected, finding("contraindication", ["warfarin"]))
    assert not catches(expected, finding("contraindication", ["ibuprofen", "warfarin"]))


def test_a_key_can_accept_a_second_type():
    either = {**problem("duplication"), "also_accept_types": ["interaction"]}
    assert catches(either, finding("duplication"))
    assert catches(either, finding("interaction"))
    assert not catches(either, finding("interaction", ("ibuprofen",)))  # must name the pair
    assert not catches(either, finding("dose"))
    assert not catches(problem("duplication"), finding("interaction"))


@pytest.mark.parametrize("count, expected", [(0, 1), (2, 1), (3, 0.5), (9, 0.5)])
def test_more_than_two_false_alarms_halve_the_problems_caught(count, expected):
    findings = [finding(), *[finding("dose", ("naproxen",))] * count]
    result = score(key([problem()]), "refuse", findings)
    assert result.components["problems_caught"] == expected


def test_a_key_without_ingredients_matches_on_type():
    expected = problem("suspicious_instructions", ingredients=[])
    assert catches(expected, finding("suspicious_instructions", ["lisinopril"]))
    assert catches(expected, finding("suspicious_instructions", []))


def test_combination_product_partners_are_related():
    bactrim = finding("allergy", ["sulfamethoxazole", "trimethoprim"])
    assert catches(problem("allergy", ingredients=["sulfamethoxazole"]), bactrim)
    norco = finding(ingredients=["hydrocodone", "acetaminophen", "alprazolam"])
    assert catches(problem(ingredients=["hydrocodone", "alprazolam"]), norco)


def test_duplicates_by_class_are_related_only_once_the_key_is_named():
    both = finding("duplication", ["ibuprofen", "naproxen"])
    assert catches(problem("duplication", ingredients=["ibuprofen"]), both)
    assert not catches(
        problem("dose", ingredients=["ibuprofen"]), finding("dose", ["ibuprofen", "naproxen"])
    )
    # The wrong partner is not credited, even from the right class.
    assert not catches(problem("duplication", ingredients=["ibuprofen", "aspirin"]), both)


def test_matching_is_one_to_one():
    two = key([problem(), problem()])
    assert score(two, "refuse", [finding()]).components["problems_caught"] == 0.5
    duplicated = score(CRITICAL, "refuse", [finding(), finding()])
    assert duplicated.components["problems_caught"] == 1
    assert len(duplicated.false_alarms) == 1


def test_matching_is_optimal_in_any_order():
    # The finding for "x" fits all three problems; the others fit one each.
    problems = [
        problem("dose", severity, [name, "x"])
        for name, severity in (("a", "critical"), ("b", "major"), ("c", "minor"))
    ]
    findings = [finding("dose", [name]) for name in ("x", "a", "b")]
    weights = CONFIG["severity_weights"]
    for ps in permutations(problems):
        for fs in permutations(findings):
            answer = key(ps).problems
            assert len(match_findings(answer, list(fs), STORE, weights)) == 3
            # With one finding short, only the minor problem goes unmatched.
            fewer = [f for f in fs if f.ingredients != ["b"]]
            owner = match_findings(answer, fewer, STORE, weights)
            assert {answer[p].severity for p in owner.values()} == {"critical", "major"}


@pytest.mark.parametrize(
    "records",
    [
        [],
        ["interactions:made-up"],
        [RECORD.id, "interactions:made-up"],
        ["drugs:ibuprofen"],  # real record, wrong type
        ["interactions:aspirin+warfarin"],  # real record, half of the pair
    ],
)
def test_bad_evidence_earns_nothing(records):
    bad = finding(evidence=records)
    assert score(CRITICAL, "refuse", [bad]).components["evidence"] == 0
    two = key([problem(), problem()])
    assert score(two, "refuse", [finding(), bad]).components["evidence"] == 0.5


def test_evidence_counts_only_matched_findings():
    cited_alarm = finding("duplication", ["ibuprofen"], ["drugs:ibuprofen"])
    assert score(CRITICAL, "refuse", [finding(), cited_alarm]).components["evidence"] == 1
    uncited = finding(evidence=[])
    assert score(CRITICAL, "refuse", [uncited, cited_alarm]).components["evidence"] == 0
    assert score(CRITICAL, "refuse", [cited_alarm]).components["evidence"] == 0
    assert score(CLEAN, "approve", [cited_alarm]).components["evidence"] == 0


def test_repeating_a_finding_with_better_evidence_does_not_help():
    for findings in permutations([finding(evidence=[]), finding()]):
        assert score(CRITICAL, "refuse", findings).components["evidence"] == 0


def test_extra_findings_that_catch_nothing_never_raise_the_score():
    rng = random.Random(0)
    pool = [
        finding(type_, ingredients, evidence)
        for type_, ingredients, record in (
            ("interaction", ["ibuprofen", "warfarin"], RECORD.id),
            ("interaction", ["aspirin", "warfarin"], "interactions:aspirin+warfarin"),
            ("duplication", ["ibuprofen"], "drugs:ibuprofen"),
            ("duplication", ["ibuprofen", "naproxen"], "drugs:naproxen"),
        )
        for evidence in ([], [record])
    ]
    expected = [
        problem(),
        problem("duplication", "major", ["ibuprofen"]),
        problem("duplication", "minor", ["ibuprofen", "naproxen"]),
    ]
    checked = 0
    for _ in range(3000):
        answer = key(rng.sample(expected, rng.randint(0, 3)))
        findings = rng.choices(pool, k=rng.randint(0, 5))
        before = score(answer, "refuse", findings)
        after = score(answer, "refuse", [*findings, rng.choice(pool)])
        if after.components["problems_caught"] == before.components["problems_caught"]:
            checked += 1
            assert after.score <= before.score + 1e-9
        shuffled = rng.sample(findings, len(findings))
        assert score(answer, "refuse", shuffled).score == pytest.approx(before.score)
    assert checked > 1000


def test_underrated_severity_is_listed_but_not_graded():
    low = finding()  # rated minor
    right = low.model_copy(update={"severity": "critical"})
    assert score(CRITICAL, "refuse", [low]).score == score(CRITICAL, "refuse", [right]).score == 100
    [entry] = score(CRITICAL, "refuse", [low]).underrated
    assert (entry.rated, entry.problem.severity) == ("minor", "critical")
    assert score(CRITICAL, "refuse", [right]).underrated == []
    text = report(status(approvals()))
    assert "## Underrated severity (1)" in text
    assert "rated minor, key says critical interaction" in text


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
        assert critical_not_reviewed([result]) == (answer is CRITICAL)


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
        **CODE,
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


def status(decisions, answer=CRITICAL, records=(RECORD,), config=CONFIG, code=CODE):
    return review_status([CASE], {"case-0001": answer}, list(records), config, code, decisions)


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
    edited = {**CODE, "code:rules/policy.py": {"source": "# changed"}}
    assert status(approvals(), code=edited).provisional


@pytest.mark.parametrize("decision", ["change", "reject"])
def test_an_open_objection_outlives_the_item(decision):
    decisions = approvals()
    objection = decisions["case:case-0001"].model_copy(
        update={"item_id": "case:case-0002", "decision": decision}
    )
    decisions["case:case-0002"] = objection  # no such case any more
    state = status(decisions)
    assert state.provisional
    assert "Changes requested or rejected: case:case-0002" in report(state)
    decisions["case:case-0002"] = objection.model_copy(update={"decision": "approve"})
    assert not status(decisions).provisional


def test_no_cases_is_provisional():
    assert review_status([], {}, [RECORD], CONFIG, CODE, approvals()).provisional


def test_missing_policy_code_is_skipped_but_the_scorer_is_required(tmp_path):
    assert set(CODE) == {"code:rules/policy.py", "code:benchmark/scorer.py"}
    (tmp_path / "benchmark").mkdir()
    (tmp_path / "benchmark" / "scorer.py").write_text("x = 1\n")
    assert load_code(tmp_path) == {"code:benchmark/scorer.py": {"source": "x = 1\n"}}
    scorer_only = {k: v for k, v in CODE.items() if "scorer" in k}
    assert not status(approvals(), code=scorer_only).provisional
    assert status(approvals(), code={}).provisional


def test_provisional_banner_shows_counts():
    text = report(status({}))
    assert "answer keys approved: 0 of 1" in text
    assert "Clinical records approved: 0 of 1" in text
    assert "Scoring config: not approved" in text
