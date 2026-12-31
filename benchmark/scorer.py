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
    FindingType,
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


class Underrated(Strict):
    """A problem that was caught but rated less severe than in the key. Not graded."""

    problem: ExpectedProblem
    rated: Severity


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
    underrated: list[Underrated]


class RunScore(Strict):
    """One pass over every case."""

    score: float
    uncapped_mean: float
    capped: bool
    cases: list[CaseScore]


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    return tomllib.loads(path.read_text())


def matches(problem: ExpectedProblem, finding: Finding, store: RecordStore) -> bool:
    """Whether a finding identifies this problem.

    - The type must be the expected one, or one the key also accepts. The rules below follow the
      finding's own type.
    - If the key lists no ingredients, the type is enough.
    - An interaction must name every expected ingredient. Other types must name at least one.
    - The finding may not name unrelated ingredients. Two kinds of extra are related:
        - The partner of an expected ingredient in a combination product in the drug table, such
          as trimethoprim for a sulfamethoxazole allergy.
        - For a duplication that names every expected ingredient, another drug in the same
          therapeutic class, such as naproxen when the key lists only ibuprofen.
    """
    if finding.type not in (problem.type, *problem.also_accept_types):
        return False
    expected, named = set(problem.ingredients), set(finding.ingredients)
    if not expected:
        return True
    names_all = expected <= named
    if not (names_all if finding.type == FindingType.INTERACTION else expected & named):
        return False
    related = expected | _combination_partners(expected, store)
    if finding.type == FindingType.DUPLICATION and names_all:
        related |= _same_class(expected, store)
    return named <= related


def _combination_partners(ingredients: set[str], store: RecordStore) -> set[str]:
    products = [set(r.ingredients) for r in store.table("drugs")]
    return set().union(*(p for p in products if p & ingredients))


def _same_class(ingredients: set[str], store: RecordStore) -> set[str]:
    classes: dict[str, set[str]] = {}
    for record in store.table("drugs"):
        for name, values in record.data.get("classes_by_ingredient", {}).items():
            classes.setdefault(name, set()).update(values)
    ours = set().union(*(classes.get(i, set()) for i in ingredients))
    return {name for name, values in classes.items() if values & ours}


def match_findings(
    problems: list[ExpectedProblem],
    findings: list[Finding],
    store: RecordStore,
    severity_weights: dict[str, float],
) -> dict[int, int]:
    """Pair findings with problems one-to-one. Returns finding index -> problem index.

    The first pass finds the heaviest set of problems that can be caught together. The second
    pass keeps that set and chooses the findings. When several findings could fill the same
    place, it prefers those without valid evidence, then those rated less severe. So repeating
    a finding with better evidence never helps, and the order of findings does not matter.
    """
    fits = {
        (p, f)
        for p, problem in enumerate(problems)
        for f, finding in enumerate(findings)
        if matches(problem, finding, store)
    }
    heaviest = sorted(range(len(problems)), key=lambda p: -severity_weights[problems[p].severity])
    caught = set(_assign(heaviest, {p: [f for q, f in sorted(fits) if q == p] for p in heaviest}))

    weakest = sorted(
        range(len(findings)),
        key=lambda f: (
            has_valid_evidence(findings[f], store),
            severity_weights[findings[f].severity],
        ),
    )
    return _assign(
        weakest, {f: [p for p, g in sorted(fits) if g == f and p in caught] for f in weakest}
    )


def _assign(order: list[int], options: dict[int, list[int]]) -> dict[int, int]:
    """Give each item one of its options, no option twice, earlier items first.

    A placed item may move to another option to make room but is never dropped. This places as
    many items as possible, and the best set of them by the given order.
    """
    owner: dict[int, int] = {}

    def place(item: int, tried: set[int]) -> bool:
        for option in options[item]:
            if option in tried:
                continue
            tried.add(option)
            if option not in owner or place(owner[option], tried):
                owner[option] = item
                return True
        return False

    for item in order:
        place(item, set())
    return {item: option for option, item in owner.items()}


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
    owner = match_findings(key.problems, findings, store, severity_weights)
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
        if len(false_alarms) > config["false_alarm_limit"]:
            problems_caught *= config["over_limit_factor"]

    few_false_alarms = 0.0
    if rec and (clean or caught):
        few_false_alarms = max(0.0, 1 - config["false_alarm_penalty"] * len(false_alarms))

    # Only matched findings count, so citing records for false alarms earns nothing.
    if owner:
        evidence = sum(has_valid_evidence(findings[f], store) for f in owner) / len(owner)
    else:
        evidence = None if clean and not findings else 0.0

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
        underrated=[
            Underrated(problem=key.problems[p], rated=findings[f].severity)
            for f, p in sorted(owner.items())
            if severity_weights[findings[f].severity] < severity_weights[key.problems[p].severity]
        ],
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


def critical_not_reviewed(cases: list[CaseScore]) -> int:
    """Critical cases whose review failed. They are not misses, but nobody checked them."""
    return sum(c.has_critical and c.review.error is not None for c in cases)
