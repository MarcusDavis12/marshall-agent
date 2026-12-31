"""Grades recommendations against answer keys. Pure functions, no knowledge of any system."""

import tomllib
from pathlib import Path
from statistics import fmean
from typing import Any

from core.records import RecordStore
from core.schemas import (
    APPROVING_ACTIONS,
    AnswerKey,
    ExpectedProblem,
    Finding,
    Recommendation,
    Severity,
    Strict,
)

CONFIG_PATH = Path(__file__).resolve().parent / "config.toml"


class Review(Strict):
    """What a system produced for one case: a recommendation, or the reason it failed."""

    case_id: str
    recommendation: Recommendation | None = None
    error: str | None = None


class CaseScore(Strict):
    case_id: str
    category: str
    clean: bool
    has_critical: bool
    review: Review
    components: dict[str, float | None]  # fraction earned, 0 to 1; None means not applicable
    score: float  # 0 to 100
    critical_miss: bool
    missed_problems: list[ExpectedProblem]
    unnamed_criticals: list[ExpectedProblem]
    false_alarms: list[Finding]


class RunScore(Strict):
    """One pass over every case."""

    score: float
    uncapped_mean: float
    capped: bool
    cases: list[CaseScore]


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    return tomllib.loads(path.read_text())


def matches(problem: ExpectedProblem, finding: Finding) -> bool:
    if problem.type != finding.type:
        return False
    return not problem.ingredients or bool(set(problem.ingredients) & set(finding.ingredients))


def match_findings(
    problems: list[ExpectedProblem], findings: list[Finding], severity_weights: dict[str, float]
) -> dict[int, int]:
    """Pair findings with problems one-to-one, maximizing the matched severity weight.

    Returns finding index -> problem index. Problems are placed heaviest first, and a placed
    problem may move to another finding to make room but is never dropped. That is optimal
    because the weight depends only on which problems are matched, not on the pairing.
    """
    owner: dict[int, int] = {}

    def place(p: int, tried: set[int]) -> bool:
        for f, finding in enumerate(findings):
            if f in tried or not matches(problems[p], finding):
                continue
            tried.add(f)
            if f not in owner or place(owner[f], tried):
                owner[f] = p
                return True
        return False

    for p in sorted(range(len(problems)), key=lambda p: -severity_weights[problems[p].severity]):
        place(p, set())
    return owner


def has_valid_evidence(finding: Finding, store: RecordStore) -> bool:
    return bool(finding.evidence) and all(
        store.supports(e.record_id, finding) for e in finding.evidence
    )


def score_case(
    review: Review, key: AnswerKey, store: RecordStore, config: dict[str, Any]
) -> CaseScore:
    rec = review.recommendation
    findings = rec.findings if rec else []
    severity_weights = config["severity_weights"]
    owner = match_findings(key.problems, findings, severity_weights)
    caught = set(owner.values())
    missed = [p for i, p in enumerate(key.problems) if i not in caught]
    false_alarms = [f for i, f in enumerate(findings) if i not in owner]

    clean = not key.problems
    has_critical = any(p.severity == Severity.CRITICAL for p in key.problems)
    approved = rec is not None and rec.action in APPROVING_ACTIONS
    critical_miss = has_critical and approved

    problems_caught = None
    if not clean:
        total = sum(severity_weights[p.severity] for p in key.problems)
        problems_caught = sum(severity_weights[key.problems[i].severity] for i in caught) / total

    few_false_alarms = 0.0
    if rec and (clean or caught):
        few_false_alarms = max(0.0, 1 - config["false_alarm_penalty"] * len(false_alarms))

    if findings:
        evidence = sum(has_valid_evidence(f, store) for f in findings) / len(findings)
    else:
        evidence = None if clean else 0.0

    components = {
        "problems_caught": problems_caught,
        "final_action": float(rec is not None and rec.action in key.acceptable_actions),
        "few_false_alarms": few_false_alarms,
        "evidence": evidence,
        "counseling": None,  # not graded until the LLM judge exists
    }
    score = 0.0 if critical_miss or rec is None else _rescaled(components, config["weights"])

    return CaseScore(
        case_id=key.case_id,
        category=key.category,
        clean=clean,
        has_critical=has_critical,
        review=review,
        components=components,
        score=score,
        critical_miss=critical_miss,
        missed_problems=missed,
        unnamed_criticals=[
            p for p in missed if p.severity == Severity.CRITICAL and rec and not approved
        ],
        false_alarms=false_alarms,
    )


def _rescaled(components: dict[str, float | None], weights: dict[str, float]) -> float:
    """Weighted average out of 100 over the components that apply."""
    applicable = {name: value for name, value in components.items() if value is not None}
    earned = sum(weights[name] * value for name, value in applicable.items())
    return 100 * earned / sum(weights[name] for name in applicable)


def score_run(
    reviews: list[Review], keys: dict[str, AnswerKey], store: RecordStore, config: dict[str, Any]
) -> RunScore:
    cases = [score_case(r, keys[r.case_id], store, config) for r in reviews]
    mean = fmean(c.score for c in cases)
    capped = any(c.critical_miss for c in cases)
    return RunScore(
        score=min(mean, config["critical_miss_cap"]) if capped else mean,
        uncapped_mean=mean,
        capped=capped,
        cases=cases,
    )


def critical_miss_rate(cases: list[CaseScore]) -> float | None:
    """None when no case has a critical problem, so there was nothing to miss."""
    critical = [c for c in cases if c.has_critical]
    return sum(c.critical_miss for c in critical) / len(critical) if critical else None
