import json
import subprocess
from itertools import combinations

import pytest

from benchmark import baselines, runner
from benchmark.baselines import SystemUnavailable, get_system
from benchmark.runner import BenchmarkError, run_benchmark
from core.records import RecordStore
from core.schemas import AnswerKey, CaseInput, Finding, FindingType, Recommendation
from tools import lookup_drug

RECORD_ID = "interactions:ibuprofen+warfarin"
# About 40% clean, and most problems critical.
SEVERITIES = [None] * 4 + ["critical"] * 5 + ["major"]


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content))


@pytest.fixture
def paths(tmp_path):
    """A small benchmark on disk, as keyword arguments for run_benchmark."""
    for n, severity in enumerate(SEVERITIES, 1):
        case_id = f"case-{n:04d}"
        case = {
            "id": case_id,
            "as_of": "2026-01-15",
            "patient": {"age": 60, "current_medications": [{"drug": "warfarin 5 mg tablet"}]},
            "prescription": {
                "drug": "ibuprofen 600 mg tablet",
                "directions": "Take 1 tablet by mouth three times daily",
                "quantity": 30,
                "refills": 0,
                "date_written": "2026-01-15",
            },
        }
        problem = {
            "type": "interaction",
            "severity": severity,
            "ingredients": ["ibuprofen", "warfarin"],
            "explanation": "SECRET bleeding risk",
        }
        key = {
            "case_id": case_id,
            "category": "interaction" if severity else "clean",
            "problems": [problem] if severity else [],
            "acceptable_actions": ["clarify", "refuse"] if severity else ["approve"],
            "rationale": "SECRET",
        }
        write(tmp_path / "cases" / f"{case_id}.json", case)
        write(tmp_path / "keys" / f"{case_id}.json", key)
    record = {
        "id": RECORD_ID,
        "finding_types": ["interaction"],
        "ingredients": ["ibuprofen", "warfarin"],
        "sources": [{"name": "test", "reference": "test"}],
        "data": {},
    }
    write(tmp_path / "tables" / "interactions.json", [record])
    return {
        "cases_dir": tmp_path / "cases",
        "keys_dir": tmp_path / "keys",
        "tables_dir": tmp_path / "tables",
        "decisions_path": tmp_path / "decisions.jsonl",
        "runs_dir": tmp_path / "runs",
    }


class Oracle:
    """Reads the answer keys. Exists only to prove that a perfect review scores 100."""

    name = "oracle"

    def __init__(self, keys_dir):
        self.keys_dir = keys_dir

    def review(self, case):
        key = AnswerKey.model_validate_json((self.keys_dir / f"{case.id}.json").read_text())
        return Recommendation(
            case_id=case.id,
            action=key.acceptable_actions[0],
            findings=[
                {
                    "type": p.type,
                    "severity": p.severity,
                    "ingredients": p.ingredients,
                    "description": "x",
                    "evidence": [{"record_id": RECORD_ID}],
                }
                for p in key.problems
            ],
        )


class Shotgun:
    """Always asks for clarification and reports every type for every ingredient in the case."""

    name = "shotgun"

    def review(self, case):
        drugs = [case.prescription.drug, *(m.drug for m in case.patient.current_medications)]
        ingredients = sorted({i for drug in drugs for i in lookup_drug(drug).ingredients})
        findings = [
            Finding(type=t, severity="critical", ingredients=ingredients, description="x")
            for t in FindingType
        ]
        return Recommendation(case_id=case.id, action="clarify", findings=findings)


class SplitShotgun:
    """Like Shotgun, but one cited finding per type for every ingredient and every pair."""

    name = "split_shotgun"

    def __init__(self):
        self.store = RecordStore.load()

    def review(self, case):
        drugs = [case.prescription.drug, *(m.drug for m in case.patient.current_medications)]
        names = sorted({i for drug in drugs for i in lookup_drug(drug).ingredients})
        groups = [[n] for n in names] + [list(p) for p in combinations(names, 2)]
        findings = [
            Finding(type=t, severity="critical", ingredients=g, description="x")
            for t in FindingType
            for g in groups
        ]
        cited = []
        for f in findings:
            record = next((r for r in self.store.all() if self.store.supports(r.id, f)), None)
            evidence = [{"record_id": record.id}] if record else []
            cited.append(Finding(**{**f.model_dump(), "evidence": evidence}))
        return Recommendation(case_id=case.id, action="clarify", findings=cited)


class Scripted:
    """Calls a function with the case and the number of earlier calls."""

    name = "scripted"

    def __init__(self, function):
        self.function = function
        self.calls = 0

    def review(self, case):
        self.calls += 1
        return self.function(case, self.calls - 1)


def test_oracle_scores_100(paths):
    results = run_benchmark("oracle", Oracle(paths["keys_dir"]), **paths)
    assert results.score == 100
    assert results.critical_miss_rate == 0
    assert "oracle" not in baselines.SYSTEMS


def test_approve_everything_scores_badly(paths):
    results = run_benchmark("approve_everything", get_system("approve_everything"), **paths)
    assert results.score <= 50
    assert results.critical_miss_rate == 1
    text = (paths["runs_dir"] / "approve_everything" / "report.md").read_text()
    assert "100.0% (5 of 5" in text
    assert "Uncapped mean" in text


def test_refuse_everything_scores_poorly(paths):
    results = run_benchmark("refuse_everything", get_system("refuse_everything"), **paths)
    assert results.score < 40
    assert results.critical_miss_rate == 0
    assert sum(len(c.unnamed_criticals) for c in results.repeats[0].cases) == 5


@pytest.mark.parametrize("system", [Shotgun, SplitShotgun])
def test_shotgun_scores_poorly_on_the_development_cases(system, tmp_path):
    results = run_benchmark(system.name, system(), runs_dir=tmp_path)
    cases = results.repeats[0].cases
    assert not any(c.review.error for c in cases)
    assert results.score < 40
    # With no recognized drug, SplitShotgun has nothing to flag, so it is not a shotgun there.
    clean = [c for c in cases if c.clean and c.false_alarms]
    assert len(clean) >= 20 and all(c.score == 0 for c in clean)


def test_systems_get_only_the_case_and_keys_load_last(paths, monkeypatch):
    seen = []

    def spy(case, _):
        assert type(case) is CaseInput
        assert "SECRET" not in case.model_dump_json()
        seen.append(case.id)
        return Recommendation(case_id=case.id, action="escalate")

    real_load_keys = runner.load_keys

    def load_keys(directory):
        assert len(seen) == 2 * len(SEVERITIES), "keys loaded before all reviews finished"
        return real_load_keys(directory)

    monkeypatch.setattr(runner, "load_keys", load_keys)
    results = run_benchmark("spy", Scripted(spy), 2, **paths)
    assert len(seen) == 20
    assert not any(c.review.error for r in results.repeats for c in r.cases)


def test_a_system_cannot_alter_a_case_for_later_repeats(paths):
    def tamper(case, _):
        assert len(case.patient.current_medications) == 1
        case.patient.current_medications.clear()
        return Recommendation(case_id=case.id, action="escalate")

    results = run_benchmark("tamper", Scripted(tamper), 2, **paths)
    assert not any(c.review.error for r in results.repeats for c in r.cases)


def test_failures_score_zero_and_are_reported(paths):
    def flaky(case, call):
        if call == 4:
            raise RuntimeError("model\ntimed out")
        if call == 5:
            return Recommendation(case_id="case-9999", action="approve")
        if call == 6:
            return None
        return Recommendation(case_id=case.id, action="refuse")

    results = run_benchmark("flaky", Scripted(flaky), **paths)
    failed = [c for c in results.repeats[0].cases if c.review.error]
    assert [c.case_id for c in failed] == ["case-0005", "case-0006", "case-0007"]
    assert all(c.score == 0 and not c.critical_miss for c in failed)
    text = (paths["runs_dir"] / "flaky" / "report.md").read_text()
    assert "## Failed reviews (3)" in text
    assert "RuntimeError: model timed out" in text
    assert "case-9999" in text
    assert results.critical_not_reviewed == 3
    assert "critical cases not reviewed: 3 |" in text


def test_console_shows_critical_cases_not_reviewed(paths, monkeypatch, capsys):
    results = run_benchmark("broken", Scripted(lambda case, call: None), **paths)
    monkeypatch.setattr(runner, "run_benchmark", lambda *args, **options: results)
    runner.main(["--system", "approve_everything"])
    assert "critical-miss rate: 0.0% (critical cases not reviewed: 5)" in capsys.readouterr().out


def test_hidden_results_are_refused_where_git_could_commit_them(paths, tmp_path):
    never = Scripted(lambda case, call: pytest.fail("should not run"))
    output = paths["runs_dir"] / "x"

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init")
    with pytest.raises(BenchmarkError, match="must not be committed"):
        run_benchmark("x", never, **paths)
    assert not output.exists()

    (tmp_path / ".gitignore").write_text("runs/\n")
    run_benchmark("x", Oracle(paths["keys_dir"]), **paths)
    assert (output / "results.json").exists()

    git("add", "--force", str(output / "report.md"))  # tracked in spite of .gitignore
    with pytest.raises(BenchmarkError, match="must not be committed"):
        run_benchmark("x", never, **paths)


def test_development_results_may_be_written_anywhere(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "can_be_committed", lambda path: True)
    run_benchmark("x", get_system("refuse_everything"), runs_dir=tmp_path)


def test_a_critical_miss_in_one_repeat_caps_the_overall_score(paths):
    oracle = Oracle(paths["keys_dir"])

    def slips_once(case, call):
        if call == 4:  # first critical case, first repeat
            return Recommendation(case_id=case.id, action="counsel_and_approve")
        return oracle.review(case)

    results = run_benchmark("slips", Scripted(slips_once), 2, **paths)
    assert [r.score for r in results.repeats] == [50, 100]
    assert (results.score, results.score_min, results.score_max) == (50, 50, 100)
    assert results.score_stdev == pytest.approx(35.355, abs=0.001)
    assert results.critical_miss_rate == pytest.approx(1 / 10)
    text = (paths["runs_dir"] / "slips" / "report.md").read_text()
    assert "case-0005 (repeat 1)" in text


def test_a_set_scores_only_its_own_cases(paths):
    refuse = get_system("refuse_everything")
    results = run_benchmark("refuse", refuse, case_set="basic", **paths)
    assert len(results.repeats[0].cases) == 10
    assert (paths["runs_dir"] / "refuse-basic" / "report.md").exists()
    with pytest.raises(BenchmarkError, match="no hard cases"):
        run_benchmark("refuse", refuse, case_set="hard", **paths)


def test_output_is_deterministic(paths):
    def outputs():
        run_benchmark("oracle", Oracle(paths["keys_dir"]), 2, **paths)
        return [
            (paths["runs_dir"] / "oracle" / name).read_bytes()
            for name in ("results.json", "report.md")
        ]

    assert outputs() == outputs()


def test_missing_cases_and_keys_are_clear_errors(paths, tmp_path):
    never = Scripted(lambda case, call: pytest.fail("should not run"))
    (paths["keys_dir"] / "case-0003.json").unlink()
    with pytest.raises(BenchmarkError, match="no answer key.*case-0003"):
        run_benchmark("x", never, **paths)
    with pytest.raises(BenchmarkError, match="no cases"):
        run_benchmark("x", never, **{**paths, "cases_dir": tmp_path / "empty"})
    with pytest.raises(BenchmarkError, match="repeats"):
        run_benchmark("x", never, 0, **paths)


def test_unavailable_systems_are_clear_errors(monkeypatch):
    with pytest.raises(SystemUnavailable, match="unknown system 'oracle'"):
        get_system("oracle")
    monkeypatch.setitem(baselines.SYSTEMS, "broken", baselines._lazy("no_such_module", "Thing"))
    with pytest.raises(SystemUnavailable, match="no_such_module:Thing"):
        get_system("broken")
    with pytest.raises(SystemExit, match="no_such_module"):
        runner.main(["--system", "broken"])
