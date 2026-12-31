"""Runs a system over the benchmark and scores it.

    uv run python -m benchmark.runner --system approve_everything --repeats 3

Answer keys are loaded only after every review in every repeat has finished.

Results contain case categories and text from the answer keys. Results from hidden cases must
never be committed. For any cases outside benchmark/cases, the runner refuses to write to a path
that git does not ignore.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from benchmark.baselines import SYSTEMS, SystemUnavailable, get_system
from benchmark.loader import BENCHMARK_DIR, CASE_SETS, in_set, load_cases, load_code, load_keys
from benchmark.report import Results, render_markdown, review_status, summarize
from benchmark.scorer import Review, load_config, score_run
from core.records import TABLES_DIR, RecordStore
from core.review_log import LOG_PATH, load_decisions
from core.schemas import CaseInput, Recommendation, System

RUNS_DIR = BENCHMARK_DIR.parent / "runs"


class BenchmarkError(Exception):
    pass


def can_be_committed(path: Path) -> bool:
    """True if git tracks the path or would offer to add it. True when git cannot tell."""
    path = path.resolve()
    folder = next(p for p in path.parents if p.is_dir())
    # Drop variables such as GIT_DIR, which would point git at another repository.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"LC_ALL": "C"}
    try:
        result = subprocess.run(
            ["git", "check-ignore", "--quiet", str(path)],
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
        )
    except OSError:
        return True
    outside_git = "not a git repository" in result.stderr
    return result.returncode != 0 and not outside_git


def review_case(system: System, case: CaseInput) -> Review:
    """Any failure becomes a failed review, so one bad case cannot stop the run."""
    try:
        # The system gets its own copy, so it cannot alter the case for later repeats.
        result = system.review(case.model_copy(deep=True))
        if not isinstance(result, Recommendation):
            raise TypeError(f"returned {type(result).__name__}, not a Recommendation")
        if result.case_id != case.id:
            raise ValueError(f"returned case_id {result.case_id!r} for {case.id}")
        # Round-trip to revalidate and to detach from anything the system still holds.
        recommendation = Recommendation.model_validate_json(result.model_dump_json())
    except (Exception, SystemExit) as exc:
        return Review(case_id=case.id, error=f"{type(exc).__name__}: {exc}")
    return Review(case_id=case.id, recommendation=recommendation)


def run_benchmark(
    name: str,
    system: System,
    repeats: int = 1,
    *,
    case_set: str | None = None,
    cases_dir: Path = BENCHMARK_DIR / "cases",
    keys_dir: Path = BENCHMARK_DIR / "keys",
    tables_dir: Path = TABLES_DIR,
    decisions_path: Path = LOG_PATH,
    runs_dir: Path = RUNS_DIR,
) -> Results:
    if repeats < 1:
        raise BenchmarkError("repeats must be at least 1")
    label = f"{name}-{case_set}" if case_set else name
    output = runs_dir / label
    files = {kind: output / kind for kind in ("results.json", "report.md")}
    hidden = not cases_dir.resolve().is_relative_to(BENCHMARK_DIR / "cases")
    if hidden and any(can_be_committed(path) for path in files.values()):
        raise BenchmarkError(
            f"{cases_dir} is outside benchmark/cases, so its results must not be committed, "
            f"but git does not ignore {output}"
        )
    config = load_config()
    code = load_code()
    store = RecordStore.load(tables_dir)
    cases = [c for c in load_cases(cases_dir) if in_set(c.id, case_set)]
    if not cases:
        raise BenchmarkError(f"no {case_set or ''} cases found in {cases_dir}".replace("  ", " "))
    # Check file names only, to fail before a long run without opening any key.
    missing = [c.id for c in cases if not (keys_dir / f"{c.id}.json").exists()]
    if missing:
        raise BenchmarkError(f"no answer key in {keys_dir} for: {', '.join(missing)}")

    reviews = [[review_case(system, case) for case in cases] for _ in range(repeats)]

    keys = load_keys(keys_dir)
    status = review_status(cases, keys, store.all(), config, code, load_decisions(decisions_path))
    results = summarize(label, config, status, [score_run(r, keys, store, config) for r in reviews])

    output.mkdir(parents=True, exist_ok=True)
    text = json.dumps(results.model_dump(mode="json"), indent=2, sort_keys=True)
    files["results.json"].write_text(text + "\n")
    files["report.md"].write_text(render_markdown(results))
    return results


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Score a system on the benchmark.")
    parser.add_argument("--system", required=True, help=", ".join(SYSTEMS))
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--set", choices=CASE_SETS, help="score only this set of cases")
    args = parser.parse_args(argv)
    try:
        system = get_system(args.system)
        results = run_benchmark(args.system, system, args.repeats, case_set=args.set)
    except (BenchmarkError, SystemUnavailable) as exc:
        sys.exit(f"error: {exc}")

    rate = results.critical_miss_rate
    label = "PROVISIONAL " if results.review_status.provisional else ""
    failures = sum(c.review.error is not None for r in results.repeats for c in r.cases)
    print(f"{label}score: {results.score:.1f} / 100")
    print(
        f"critical-miss rate: {'not applicable' if rate is None else f'{rate:.1%}'}"
        f" (critical cases not reviewed: {results.critical_not_reviewed})"
    )
    if failures:
        print(f"FAILED REVIEWS: {failures}")
    print(f"report: {RUNS_DIR / results.system / 'report.md'}")


if __name__ == "__main__":
    main()
