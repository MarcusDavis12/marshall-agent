import io
import json
import os
import pty
import select
import subprocess
import sys
import time

import pytest

from benchmark import review
from benchmark.loader import load_cases, load_code, load_keys
from benchmark.report import review_status
from benchmark.scorer import load_config
from core.records import Record, RecordStore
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


# --- Reviewed code ---

CODE = review.Item("code:x.py", "code", {"source": "".join(f"    x{n} = {n}\n" for n in range(60))})


def test_code_is_shown_in_pages_with_indentation_before_any_decision(log):
    screens = len(review.pages(CODE))
    assert screens > 1
    counts, output = run([CODE], log, "a", *[""] * (screens - 1), "a")
    assert "Decisions come after the last page" in output
    assert "   1      x0 = 0" in output and "  60      x59 = 59" in output
    assert counts == {"approve": 1}
    assert is_approved(CODE.id, CODE.content, load_decisions(log))


def test_leaving_code_early_saves_nothing(log):
    run([CODE], log, "s")
    run([CODE], log, "q")
    assert not log.exists()


def test_code_cannot_control_the_terminal():
    item = review.Item("code:x.py", "code", {"source": "a = 1  # \x1b[2J\u202e\n"})
    assert "\x1b" not in review.render(item) and "\u202e" not in review.render(item)


def test_config_option_covers_the_code(monkeypatch, capsys, log):
    monkeypatch.setattr("sys.stdin", io.StringIO())
    review.main(["--status", "--only", "config"], log_path=log)
    assert "code: 2 total, 2 not reviewed" in capsys.readouterr().out


def test_approving_every_item_clears_provisional(log):
    """The review tool and the report must agree on every item ID and its content."""
    store = RecordStore.load()
    items = [
        *review.case_items(),
        *review.record_items(store),
        *review.config_items(),
        *review.code_items(),
    ]
    review.review(items, log, lambda text: "" if text.startswith("Page") else "a", lambda _: None)
    state = review_status(
        load_cases(), load_keys(), store.all(), load_config(), load_code(), load_decisions(log)
    )
    assert not state.provisional


# --- Protecting the real decisions file ---


@pytest.fixture
def real_log(tmp_path, monkeypatch):
    path = tmp_path / "review" / "decisions.jsonl"
    monkeypatch.setattr(review, "LOG_PATH", path)
    monkeypatch.setattr("sys.stdin", io.StringIO())
    return path


def assert_protected(path):
    with pytest.raises(PermissionError):
        review.record_decision(ITEM, "approve", "", path)


def test_real_log_is_recognized_before_it_exists(real_log, tmp_path):
    assert_protected(real_log)
    assert_protected(tmp_path / "Review" / "DECISIONS.jsonl")
    assert_protected(tmp_path / "other" / ".." / "review" / "decisions.jsonl")
    (tmp_path / "link").symlink_to(real_log)
    assert_protected(tmp_path / "link")
    assert not review.is_real_log(tmp_path / "review" / "other.jsonl")
    assert not review.is_real_log(tmp_path / "decisions.jsonl")


def test_real_log_is_recognized_once_it_exists(real_log, tmp_path):
    real_log.parent.mkdir()
    real_log.touch()
    (tmp_path / "symlink").symlink_to(real_log)
    os.link(real_log, tmp_path / "hardlink")
    spellings = [real_log, tmp_path / "symlink", tmp_path / "hardlink"]
    respelled = tmp_path / "REVIEW" / "Decisions.jsonl"
    if respelled.exists():  # a filesystem that ignores case, as on macOS
        spellings.append(respelled)
    for path in spellings:
        assert_protected(path)
    assert not review.is_real_log(tmp_path / "review" / "other.jsonl")


# --- Typed-ahead input ---


def test_pasted_lines_cannot_approve_unread_items(log):
    """Runs the real prompt in a pseudo-terminal, with answers sent before it is ready."""
    script = (
        "from pathlib import Path\n"
        "from benchmark import review\n"
        "items = [review.Item(f'config:{n}', 'config', {'x': n}) for n in range(3)]\n"
        f"review.review(items, Path({str(log)!r}))\n"
    )
    master, slave = pty.openpty()
    os.write(master, b"a\na\na\n")
    process = subprocess.Popen(
        [sys.executable, "-c", script],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        cwd=review.BENCHMARK_DIR.parent,
    )
    os.close(slave)
    try:
        output = read_until(master, b"[q]uit > ")
        assert b"1 of 3" in output and b"2 of 3" not in output
        os.write(master, b"a\na\na\n")  # only the first answer is for something on screen
        assert b"2 of 3" in read_until(master, b"[q]uit > ")
        os.write(master, b"q\n")
        read_until(master, b"Skipped 0.")
        process.wait(timeout=10)
    finally:
        process.kill()
        os.close(master)
    assert list(load_decisions(log)) == ["config:0"]


def read_until(fd, expected, seconds=10):
    output, deadline = b"", time.monotonic() + seconds
    while expected not in output:
        ready, _, _ = select.select([fd], [], [], max(0, deadline - time.monotonic()))
        assert ready, f"timed out waiting for {expected!r}, got {output!r}"
        output += os.read(fd, 4096)
    return output


def test_case_items_can_be_limited_to_one_set():
    basic = review.case_items("basic")
    assert [i.id for i in basic] == [f"case:case-{n:04d}" for n in range(1, 21)]


def test_a_second_accepted_type_is_shown():
    case = next(c for c in load_cases() if c.id == "case-0016")
    key = load_keys()["case-0016"]
    content = {"case": case.model_dump(mode="json"), "key": key.model_dump(mode="json")}
    rows = review.show_case(content)
    assert "or reported as interaction" in " ".join(" ".join(rows).split())
