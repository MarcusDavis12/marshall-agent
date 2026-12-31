import io
import json

import pytest

from benchmark import review
from benchmark.loader import load_cases, load_keys
from core.records import Record
from core.review_log import LOG_PATH, content_hash, is_approved, load_decisions

ITEM = review.Item("config:scoring", "config", {"weights": {"action": 25}})
EDITED = review.Item("config:scoring", "config", {"weights": {"action": 30}})
OTHER = review.Item("config:other", "config", {"x": 1})


@pytest.fixture(autouse=True)
def real_log_untouched():
    before = LOG_PATH.read_bytes() if LOG_PATH.exists() else None
    yield
    assert (LOG_PATH.read_bytes() if LOG_PATH.exists() else None) == before


@pytest.fixture
def log(tmp_path):
    return tmp_path / "review" / "decisions.jsonl"


def run(items, log, *answers):
    """Review with scripted answers; running out of answers acts like Ctrl-D."""
    remaining, output = list(answers), []

    def ask(prompt):
        if not remaining:
            raise EOFError
        return remaining.pop(0)

    counts = review.review(items, log, ask, output.append)
    return counts, "\n".join(output)


def test_case_ids_and_contents_match_the_scorer_contract():
    case, key = load_cases()[0], load_keys()["case-0001"]
    item = review.case_items()[0]
    assert item.id == "case:case-0001"
    assert item.content == {
        "case": case.model_dump(mode="json"),
        "key": key.model_dump(mode="json"),
    }


def test_approval_is_saved_and_not_asked_again(log):
    run([ITEM], log, "a")
    assert is_approved(ITEM.id, ITEM.content, load_decisions(log))
    assert "Nothing left" in run([ITEM], log)[1]


def test_quitting_keeps_earlier_answers(log):
    run([ITEM, OTHER], log, "a", "q")
    assert list(load_decisions(log)) == [ITEM.id]


def test_skip_and_end_of_input_save_nothing(log):
    run([ITEM, OTHER], log, "s")
    assert not log.exists()


@pytest.mark.parametrize("answer", ["c", "r"])
def test_change_and_reject_require_a_comment(log, answer):
    run([ITEM], log, "", "x", answer, "  ", answer, "wrong weight")
    [entry] = [json.loads(row) for row in log.read_text().splitlines()]
    assert entry["comment"] == "wrong weight"
    assert entry["content_hash"] == content_hash(ITEM.content)
    output = run([ITEM], log)[1]
    assert "wrong weight" in output and "Not edited since then" in output


def test_edited_item_comes_back_marked(log):
    run([ITEM], log, "a")
    output = run([EDITED], log)[1]
    assert "CHANGED SINCE APPROVAL" in output
    assert "1 changed since approval" in review.status_report([EDITED], load_decisions(log))


def test_every_case_renders_fully():
    for item in review.case_items():
        text = " ".join(review.render(item).split())
        case, key = item.content["case"], item.content["key"]
        assert case["prescription"]["drug"] in text
        assert " ".join(key["rationale"].split()) in text
        assert "{" not in text


def test_record_shows_values_source_quote_and_url():
    record = Record(
        id="dose_limits:x",
        finding_types=["dose"],
        ingredients=["x"],
        sources=[{"name": "DailyMed", "reference": "test", "url": "https://e.test", "quote": "Q"}],
        data={"max_mg_per_day": 15, "adult": {"routes": ["oral"]}, "rows": [{"a": 1}]},
    )
    text = review.render(review.Item(f"record:{record.id}", "r", record.model_dump(mode="json")))
    for expected in ["max mg per day: 15", "routes: oral", "a: 1", '"Q"', "https://e.test"]:
        assert expected in text


def test_untrusted_text_cannot_control_the_terminal():
    assert "\x1b" not in review.clean("a\x1b[2Jb\nc") and "\n" not in review.clean("a\nb")


def test_refuses_without_a_terminal(log, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("a\n" * 50))
    assert review.main([], log_path=log) == 2
    assert not log.exists()
    assert "interactive terminal" in capsys.readouterr().err
    with pytest.raises(PermissionError):
        review.record_decision(ITEM, "approve", "", LOG_PATH)


def test_status_is_read_only(log, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO())
    assert review.main(["--status", "--only", "cases"], log_path=log) == 0
    assert "cases: 20 total, 20 not reviewed" in capsys.readouterr().out
    assert not log.exists()


def test_missing_config_is_skipped(tmp_path):
    assert review.config_items(tmp_path / "config.toml") == []
