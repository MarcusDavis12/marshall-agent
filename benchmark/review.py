"""Terminal review of answer keys, clinical records, scoring weights and code by a pharmacist.

    uv run python -m benchmark.review            review everything not yet approved
    uv run python -m benchmark.review --status   print counts, change nothing

Each answer is saved to review/decisions.jsonl at once, so quitting loses nothing.
"""

import argparse
import select
import shutil
import sys
import textwrap
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmark.loader import BENCHMARK_DIR, CASE_SETS, in_set, load_cases, load_code, load_keys
from core.records import RecordStore
from core.review_log import (
    LOG_PATH,
    Decision,
    content_hash,
    is_approved,
    load_decisions,
)

CONFIG_PATH = BENCHMARK_DIR / "config.toml"
CHOICES = {"a": "approve", "c": "change", "r": "reject", "s": "skip", "q": "quit"}
STATUSES = ["approved", "changed since approval", "change requested", "rejected", "not reviewed"]


@dataclass(frozen=True)
class Item:
    id: str
    group: str  # "cases", "records: <table>", "config" or "code"
    content: Any  # exactly what the scorer hashes; do not reshape


# --- Collecting items ---


def case_items(case_set: str | None = None) -> list[Item]:
    keys = load_keys()
    items = []
    for case in load_cases():
        if not in_set(case.id, case_set):
            continue
        if case.id not in keys:
            raise ValueError(f"{case.id} has no answer key")
        content = {
            "case": case.model_dump(mode="json"),
            "key": keys[case.id].model_dump(mode="json"),
        }
        items.append(Item(f"case:{case.id}", "cases", content))
    return items


def record_items(store: RecordStore, table: str | None = None) -> list[Item]:
    records = store.all() if table is None else store.table(table)
    return [
        Item(f"record:{r.id}", f"records: {r.id.split(':')[0]}", r.model_dump(mode="json"))
        for r in records
    ]


def config_items(path: Path = CONFIG_PATH) -> list[Item]:
    if not path.exists():
        return []
    return [Item("config:scoring", "config", tomllib.loads(path.read_text()))]


def code_items() -> list[Item]:
    return [Item(item_id, "code", content) for item_id, content in load_code().items()]


def status_of(item: Item, decisions: dict[str, Decision]) -> str:
    if is_approved(item.id, item.content, decisions):
        return "approved"
    decision = decisions.get(item.id)
    if decision is None:
        return "not reviewed"
    return {
        "approve": "changed since approval",
        "change": "change requested",
        "reject": "rejected",
    }[decision.decision]


# --- Showing items ---


def clean(value: Any) -> str:
    """Plain text for one value, with control characters removed so data cannot drive the screen."""
    if value is None:
        return "not recorded"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:g}" if abs(value) < 1e6 else str(value)
    text = " ".join(str(value).split())
    return "".join(ch if ch.isprintable() else "?" for ch in text)


def line(label: str, value: Any, indent: int = 2) -> str:
    head = f"{' ' * indent}{label}: "
    width = min(shutil.get_terminal_size((100, 24)).columns, 100)
    hang = " " * min(len(head), 22)
    return textwrap.fill(
        clean(value),
        max(width, 40),
        initial_indent=head,
        subsequent_indent=hang,
        break_on_hyphens=False,  # never split "6-25 mg"
    ) or head.rstrip(": ")


def bullets(label: str, values: list[str], indent: int = 2) -> list[str]:
    if not values:
        return [line(label, "none", indent)]
    pad = " " * indent
    return [f"{pad}{label}:"] + [
        textwrap.fill(
            clean(v),
            max(min(shutil.get_terminal_size((100, 24)).columns, 100), 40),
            initial_indent=f"{pad}  - ",
            subsequent_indent=f"{pad}    ",
            break_on_hyphens=False,
        )
        for v in values
    ]


def generic(label: str, value: Any, indent: int = 2) -> list[str]:
    """Readable lines for nested data whose shape is not known here."""
    name = clean(label).replace("_", " ")
    if isinstance(value, dict):
        rows = [row for k, v in value.items() for row in generic(k, v, indent + 2)]
        return [f"{' ' * indent}{name}:"] + rows if rows else [line(name, "none", indent)]
    if isinstance(value, list):
        if any(isinstance(v, dict | list) for v in value):
            return [
                row for i, v in enumerate(value, 1) for row in generic(f"{name} {i}", v, indent)
            ]
        return [line(name, ", ".join(clean(v) for v in value) or "none", indent)]
    return [line(name, value, indent)]


def show_case(content: dict[str, Any]) -> list[str]:
    case, key = content["case"], content["key"]
    patient, rx = case["patient"], case["prescription"]
    meds = [
        m["drug"] + (f": {m['directions']}" if m["directions"] else " (no directions recorded)")
        for m in patient["current_medications"]
    ]
    fills = [
        f"{f['date_filled']}: {f['drug']}, quantity {clean(f['quantity'])}, "
        f"{f['days_supply']} days' supply"
        for f in patient["fill_history"]
    ]
    rows = [
        f"PATIENT (synthetic), as of {case['as_of']}",
        line("Age", patient["age"]),
        line("Sex", patient["sex"]),
        line("Weight (kg)", patient["weight_kg"]),
        line("Pregnant", patient["pregnant"]),
        line("CrCl (mL/min)", patient["crcl_ml_min"]),
        *bullets("Conditions", patient["conditions"]),
        *bullets(
            "Allergies",
            [f"{a['substance']}: {clean(a['reaction'])}" for a in patient["allergies"]],
        ),
        *bullets("Current medications", meds),
        *bullets("Fill history", fills),
        "",
        "PRESCRIPTION",
        line("Drug", rx["drug"]),
        line("Directions", rx["directions"]),
        line("Quantity", rx["quantity"]),
        line("Refills", rx["refills"]),
        line("Date written", rx["date_written"]),
        line("Schedule", rx["schedule"] or "none given"),
        line("Prescriber", rx["prescriber_specialty"]),
        line("Notes", rx["notes"] or "none"),
        "",
        "DRAFT ANSWER KEY",
        line("Category", key["category"]),
    ]
    if not key["problems"]:
        rows.append(line("Problems", "none, this prescription is clean"))
    for i, p in enumerate(key["problems"], 1):
        title = f"{p['type'].replace('_', ' ')}, {p['severity']}"
        if p["ingredients"]:
            title += f" ({', '.join(p['ingredients'])})"
        if p["also_accept_types"]:
            title += f", or reported as {' or '.join(p['also_accept_types']).replace('_', ' ')}"
        rows += [line(f"Problem {i}", title), line("Why", p["explanation"], 4)]
    rows += [
        line("Acceptable actions", ", ".join(key["acceptable_actions"]).replace("_", " ")),
        *bullets("Counseling points", key["counseling_points"]),
        line("Rationale", key["rationale"]),
    ]
    return rows


def show_record(content: dict[str, Any]) -> list[str]:
    rows = [
        line("Supports", ", ".join(content["finding_types"]).replace("_", " ") or "none"),
        line("Ingredients", ", ".join(content["ingredients"]) or "any drug"),
        "",
        "VALUES",
    ]
    for name, value in content["data"].items():
        rows += generic(name, value)
    for i, source in enumerate(content["sources"], 1):
        rows += [
            "",
            f"SOURCE {i}",
            line("Name", source["name"]),
            line("Reference", source["reference"]),
            line("Section", source["section"]),
            line("Quote", f'"{source["quote"]}"' if source["quote"] else None),
            line("URL", source["url"]),
            line("Retrieved", source["retrieved"]),
        ]
    return rows


def show_code(content: dict[str, Any]) -> list[str]:
    """Numbered source lines, keeping indentation."""
    rows = content["source"].expandtabs(4).splitlines()
    return [
        f"{n:4}  " + "".join(ch if ch.isprintable() else "?" for ch in row)
        for n, row in enumerate(rows, 1)
    ]


def pages(item: Item) -> list[str]:
    """Source code is split into screens. Everything else is shown at once."""
    rows = render(item).splitlines()
    if item.group != "code":
        return ["\n".join(rows)]
    size = max(shutil.get_terminal_size((100, 24)).lines - 4, 10)
    return ["\n".join(rows[i : i + size]) for i in range(0, len(rows), size)] or ["(empty file)"]


def render(item: Item) -> str:
    if item.group == "cases":
        rows = show_case(item.content)
    elif item.group == "code":
        rows = show_code(item.content)
    elif item.group == "config":
        rows = [row for k, v in item.content.items() for row in generic(k, v)]
    else:
        rows = show_record(item.content)
    return "\n".join(rows)


# --- Recording decisions ---


def is_real_log(path: Path) -> bool:
    """Whether a path leads to the real decisions file, however it is spelled or linked."""
    path, real = path.resolve(), LOG_PATH.resolve()
    if path.exists() and real.exists():
        return path.samefile(real)
    # Not created yet: compare the closest folder that exists, then the rest of the name. Ignoring
    # case is right for macOS and Windows, and only over-cautious elsewhere.
    base, rest = _split_existing(path)
    real_base, real_rest = _split_existing(real)
    return base.samefile(real_base) and rest.casefold() == real_rest.casefold()


def _split_existing(path: Path) -> tuple[Path, str]:
    base = next(p for p in (path, *path.parents) if p.exists())
    return base, path.relative_to(base).as_posix()


def discard_typed_ahead() -> None:
    """Drop input that arrived before the prompt, so pasted lines cannot answer for unread items."""
    if not sys.stdin.isatty():
        return
    import termios  # not available on Windows; failing there is safer than not discarding

    # A long paste arrives in pieces, so keep discarding until the terminal has been quiet.
    for _ in range(100):
        termios.tcflush(sys.stdin, termios.TCIFLUSH)
        if not select.select([sys.stdin], [], [], 0.05)[0]:
            return
    raise EOFError("input never stopped arriving")


def prompt(text: str) -> str:
    discard_typed_ahead()
    return input(text)


def record_decision(
    item: Item, decision: str, comment: str, log_path: Path, *, now: datetime | None = None
) -> Decision:
    if is_real_log(log_path) and not sys.stdin.isatty():
        raise PermissionError("decisions can only be recorded from an interactive terminal")
    entry = Decision(
        item_id=item.id,
        content_hash=content_hash(item.content),
        decision=decision,
        comment=comment,
        decided_at=now or datetime.now(UTC),
    )
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a") as f:
        f.write(entry.model_dump_json() + "\n")
    return entry


def ask_decision(ask: Callable[[str], str], say: Callable[[str], None]) -> tuple[str, str]:
    while True:
        answer = ask("[a]pprove  [c]hange  [r]eject  [s]kip  [q]uit > ").strip().lower()
        choice = CHOICES.get(answer) or (answer if answer in CHOICES.values() else None)
        if choice is None:
            say("Please type a, c, r, s or q.")
            continue
        if choice not in ("change", "reject"):
            return choice, ""
        comment = ask("Comment (required, leave blank to go back) > ").strip()
        if comment:
            return choice, comment
        say("Nothing saved: change and reject need a comment.")


def show(item: Item, ask: Callable[[str], str], say: Callable[[str], None]) -> bool:
    """Show every page. False if the reviewer stopped early, in which case it cannot be approved."""
    screens = pages(item)
    say("-" * 72)
    for number, screen in enumerate(screens, 1):
        say(screen)
        while number < len(screens):
            answer = ask(f"Page {number} of {len(screens)}. [Enter] next  [s]kip  [q]uit > ")
            answer = answer.strip().lower()
            if answer in ("q", "quit"):
                raise EOFError
            if answer in ("s", "skip"):
                return False
            if not answer:
                break
            say("Decisions come after the last page. Press Enter, s or q.")
    say("-" * 72)
    return True


def review(
    items: Iterable[Item],
    log_path: Path,
    ask: Callable[[str], str] = prompt,
    say: Callable[[str], None] = print,
) -> Counter[str]:
    """Go through unapproved items one at a time. Returns how many got each answer."""
    decisions = load_decisions(log_path)
    pending = [i for i in items if status_of(i, decisions) != "approved"]
    counts: Counter[str] = Counter()
    if not pending:
        say("Nothing left to review here.")
        return counts
    for number, item in enumerate(pending, 1):
        status = status_of(item, decisions)
        say(f"\n{'=' * 72}\n{number} of {len(pending)}   {item.id}   [{status.upper()}]")
        previous = decisions.get(item.id)
        if previous is not None and previous.decision != "approve":
            edited = previous.content_hash != content_hash(item.content)
            say(line("Your last comment", previous.comment, 0))
            say("Edited since then." if edited else "Not edited since then.")
        try:
            choice, comment = ask_decision(ask, say) if show(item, ask, say) else ("skip", "")
        except (EOFError, KeyboardInterrupt):
            choice, comment = "quit", ""
        if choice == "quit":
            break
        counts[choice] += 1
        if choice != "skip":
            record_decision(item, choice, comment, log_path)
    saved = counts["approve"] + counts["change"] + counts["reject"]
    say(
        f"\nSaved {saved} decision(s): {counts['approve']} approved, {counts['change']} to change, "
        f"{counts['reject']} rejected. Skipped {counts['skip']}."
    )
    return counts


def status_report(items: Iterable[Item], decisions: dict[str, Decision]) -> str:
    groups: dict[str, Counter[str]] = {}
    for item in items:
        groups.setdefault(item.group, Counter())[status_of(item, decisions)] += 1
    if not groups:
        return "Nothing to review."
    rows = []
    for group, counts in groups.items():
        detail = ", ".join(f"{counts[s]} {s}" for s in STATUSES if counts[s])
        rows.append(f"{group}: {counts.total()} total, {detail}")
    return "\n".join(rows)


# --- Command line ---


def main(argv: list[str] | None = None, *, log_path: Path = LOG_PATH) -> int:
    parser = argparse.ArgumentParser(prog="python -m benchmark.review", description=__doc__)
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    parser.add_argument("--only", choices=["cases", "records", "config"])
    parser.add_argument("--table", help="review records from this clinical table only")
    parser.add_argument("--set", choices=CASE_SETS, help="review only this set of cases")
    parser.add_argument("--status", action="store_true", help="print counts and exit")
    args = parser.parse_args(argv)
    if args.table and args.only in ("cases", "config"):
        parser.error("--table only applies to records")

    if not args.status and not sys.stdin.isatty():
        print("Refusing to record decisions: this needs an interactive terminal.", file=sys.stderr)
        return 2

    if args.set and (args.table or args.only in ("records", "config")):
        parser.error("--set only applies to cases")

    only = "records" if args.table else "cases" if args.set else args.only
    items: list[Item] = []
    if only in (None, "cases"):
        items += case_items(args.set)
    if only in (None, "records"):
        store = RecordStore.load()
        if args.table and not store.table(args.table):
            parser.error(f"no records in a table named {args.table!r}")
        items += record_items(store, args.table)
    if only in (None, "config"):
        items += config_items() + code_items()
        if not CONFIG_PATH.exists():
            print("No benchmark/config.toml yet, so scoring weights are not included.")

    if args.status:
        print(status_report(items, load_decisions(log_path)))
    else:
        review(items, log_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
