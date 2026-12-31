"""Summarizes scored runs and renders them as Markdown."""

from collections.abc import Callable, Iterable
from statistics import fmean, stdev
from typing import Any

from benchmark.scorer import CaseScore, RunScore, critical_miss_rate, critical_not_reviewed
from core.records import Record
from core.review_log import Decision, is_approved
from core.schemas import AnswerKey, CaseInput, ExpectedProblem, Finding, Strict


class ReviewStatus(Strict):
    """How much of what the score depends on a pharmacist has approved."""

    cases_approved: int
    cases_total: int
    records_approved: int
    records_total: int
    config_approved: bool
    code_approved: int
    code_total: int
    # Items whose latest decision is change or reject, even if the item has since been deleted.
    open_objections: list[str]
    provisional: bool


class Results(Strict):
    system: str
    scorer_version: str
    config: dict[str, Any]
    review_status: ReviewStatus
    score: float  # mean over repeats, capped if any repeat had a critical miss
    score_min: float
    score_max: float
    score_stdev: float | None  # sample standard deviation; None for a single repeat
    uncapped_mean: float
    critical_miss_rate: float | None
    critical_not_reviewed: int  # failed reviews of critical cases, over all repeats
    repeats: list[RunScore]


def review_status(
    cases: list[CaseInput],
    keys: dict[str, AnswerKey],
    records: list[Record],
    config: dict[str, Any],
    code: dict[str, dict[str, Any]],
    decisions: dict[str, Decision],
) -> ReviewStatus:
    cases_approved = sum(
        is_approved(
            f"case:{case.id}",
            {"case": case.model_dump(mode="json"), "key": keys[case.id].model_dump(mode="json")},
            decisions,
        )
        for case in cases
    )
    records_approved = sum(
        is_approved(f"record:{r.id}", r.model_dump(mode="json"), decisions) for r in records
    )
    config_approved = is_approved("config:scoring", config, decisions)
    code_approved = sum(
        is_approved(item_id, content, decisions) for item_id, content in code.items()
    )
    open_objections = sorted(i for i, d in decisions.items() if d.decision != "approve")
    complete = (
        config_approved
        and cases_approved == len(cases)
        and records_approved == len(records)
        and code_approved == len(code)
        and not open_objections
        and cases_approved > 0
        and records_approved > 0
        and "code:benchmark/scorer.py" in code
    )
    return ReviewStatus(
        cases_approved=cases_approved,
        cases_total=len(cases),
        records_approved=records_approved,
        records_total=len(records),
        config_approved=config_approved,
        code_approved=code_approved,
        code_total=len(code),
        open_objections=open_objections,
        provisional=not complete,
    )


def summarize(
    system: str, config: dict[str, Any], status: ReviewStatus, repeats: list[RunScore]
) -> Results:
    scores = [r.score for r in repeats]
    mean = fmean(scores)
    capped = any(r.capped for r in repeats)
    return Results(
        system=system,
        scorer_version=config["scorer_version"],
        config=config,
        review_status=status,
        score=min(mean, config["critical_miss_cap"]) if capped else mean,
        score_min=min(scores),
        score_max=max(scores),
        score_stdev=stdev(scores) if len(scores) > 1 else None,
        uncapped_mean=fmean(r.uncapped_mean for r in repeats),
        critical_miss_rate=critical_miss_rate([c for r in repeats for c in r.cases]),
        critical_not_reviewed=critical_not_reviewed([c for r in repeats for c in r.cases]),
        repeats=repeats,
    )


def render_markdown(results: Results) -> str:
    numbered = [(n, c) for n, r in enumerate(results.repeats, 1) for c in r.cases]
    cases = [c for _, c in numbered]
    many = len(results.repeats) > 1

    def section(
        title: str, describe: Callable[[CaseScore], Iterable[str]], note: str = ""
    ) -> list[str]:
        items = [
            f"- {c.case_id}{f' (repeat {n})' if many else ''}: {text}"
            for n, c in numbered
            for text in describe(c)
        ]
        intro = [note, ""] if note else []
        return ["", f"## {title} ({len(items)})", "", *intro, *(items or ["None."])]

    lines = [
        f"# Benchmark report: {results.system}",
        "",
        *_provisional_banner(results.review_status),
        "Simulated cases with synthetic patients only. Not for clinical use.",
        "",
        *_summary(results, cases),
        "",
        "## Component averages",
        "",
        *_component_table(results.config["weights"], cases),
        "",
        "## Cases",
        "",
        *_case_table(results.repeats),
        *section(
            "Critical misses",
            lambda c: [f"`{_action(c)}` despite a critical problem"] if c.critical_miss else [],
        ),
        *section(
            "Unnamed criticals",
            lambda c: map(_describe, c.unnamed_criticals),
            note="The action was not an approval, but no finding identified the critical problem.",
        ),
        *section("Missed problems", lambda c: map(_describe, c.missed_problems)),
        *section(
            "Underrated severity",
            lambda c: [
                f"rated {u.rated.value}, key says {_describe(u.problem)}" for u in c.underrated
            ],
            note="The problem was caught but rated less severe than in the key. Not graded.",
        ),
        *section("False alarms", lambda c: map(_describe, c.false_alarms)),
        *section("Failed reviews", lambda c: [_clean(c.review.error)] if c.review.error else []),
    ]
    return "\n".join(lines) + "\n"


def _provisional_banner(status: ReviewStatus) -> list[str]:
    if not status.provisional:
        return []
    config = "approved" if status.config_approved else "not approved"
    return [
        "> **PROVISIONAL: not fully reviewed by a pharmacist. Do not publish this score.**",
        ">",
        f"> Cases and answer keys approved: {status.cases_approved} of {status.cases_total}. "
        f"Clinical records approved: {status.records_approved} of {status.records_total}. "
        f"Scoring config: {config}. "
        f"Reviewed code approved: {status.code_approved} of {status.code_total}.",
        *(
            [">", f"> Changes requested or rejected: {', '.join(status.open_objections)}."]
            if status.open_objections
            else []
        ),
        "",
    ]


def _summary(results: Results, cases: list[CaseScore]) -> list[str]:
    repeats = results.repeats
    critical = sum(c.has_critical for c in cases)
    misses = sum(c.critical_miss for c in cases)
    failures = sum(c.review.error is not None for c in cases)
    rate = results.critical_miss_rate
    rate_text = "not applicable (no critical cases)"
    if rate is not None:
        rate_text = f"{rate:.1%} ({misses} of {critical} critical-case reviews)"
    rate_text += f"; critical cases not reviewed: {results.critical_not_reviewed}"

    lines = [
        "| Measure | Result |",
        "|---|---|",
        f"| Overall score | **{results.score:.1f}** out of 100 |",
    ]
    capped = sum(r.capped for r in repeats)
    if capped:
        lines.append(
            f"| Uncapped mean | {results.uncapped_mean:.1f} (critical misses cap the score at "
            f"{results.config['critical_miss_cap']}; critical misses in {capped} of "
            f"{len(repeats)} runs) |"
        )
    lines.append(f"| Critical-miss rate | {rate_text} |")
    if results.score_stdev is not None:
        lines.append(
            f"| Spread | min {results.score_min:.1f}, max {results.score_max:.1f}, "
            f"standard deviation {results.score_stdev:.1f} |"
        )
    return [
        *lines,
        f"| Failed reviews | {failures} of {len(cases)} |",
        f"| Cases | {len(repeats[0].cases)} |",
        f"| Repeats | {len(repeats)} |",
        f"| Scorer version | {results.scorer_version} |",
    ]


def _component_table(weights: dict[str, float], cases: list[CaseScore]) -> list[str]:
    groups = [cases, [c for c in cases if c.clean], [c for c in cases if not c.clean]]

    def row(label: str, weight: str, values: Callable[[list[CaseScore]], list[float]]) -> str:
        return f"| {label} | {weight} | " + " | ".join(_mean(values(g)) for g in groups) + " |"

    return [
        "Percent of the available points, before critical misses are set to zero. "
        "Case scores include that rule but not the overall cap.",
        "",
        "| Component | Weight | All cases | Clean cases | Problem cases |",
        "|---|---|---|---|---|",
        *(
            row(
                name.replace("_", " ").capitalize(),
                str(weight),
                lambda g, name=name: [
                    100 * c.components[name] for c in g if c.components[name] is not None
                ],
            )
            for name, weight in weights.items()
        ),
        row("**Case score**", "", lambda g: [c.score for c in g]),
    ]


def _case_table(repeats: list[RunScore]) -> list[str]:
    lines = ["| Case | Category | Action | Score | Notes |", "|---|---|---|---|---|"]
    for runs in zip(*(r.cases for r in repeats), strict=True):
        actions = ", ".join(dict.fromkeys(_action(c) for c in runs))
        notes = {
            "critical miss": sum(c.critical_miss for c in runs),
            "unnamed critical": sum(bool(c.unnamed_criticals) for c in runs),
            "failed": sum(c.review.error is not None for c in runs),
        }
        text = ", ".join(
            f"{note} ({count} of {len(runs)})" if len(runs) > 1 else note
            for note, count in notes.items()
            if count
        )
        score = fmean(c.score for c in runs)
        category = _clean(runs[0].category)
        lines.append(f"| {runs[0].case_id} | {category} | {actions} | {score:.1f} | {text} |")
    return lines


def _action(case: CaseScore) -> str:
    rec = case.review.recommendation
    return rec.action.value if rec else "failed"


def _describe(item: ExpectedProblem | Finding) -> str:
    text = item.explanation if isinstance(item, ExpectedProblem) else item.description
    drugs = f" [{', '.join(item.ingredients)}]" if item.ingredients else ""
    return _clean(f"{item.severity.value} {item.type.value}{drugs}: {text}")


def _mean(values: list[float]) -> str:
    return f"{fmean(values):.1f}" if values else "n/a"


def _clean(text: str) -> str:
    """Keep system-supplied text on one line and out of the table syntax."""
    return " ".join(text.split()).replace("|", "\\|")
