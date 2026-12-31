"""Runs a system over the benchmark and scores it.

    uv run python -m benchmark.runner --system approve_everything --repeats 3

Answer keys are loaded only after every review in every repeat has finished.
"""

import argparse
import json
import sys
from pathlib import Path

from benchmark.baselines import SYSTEMS, SystemUnavailable, get_system
from benchmark.loader import BENCHMARK_DIR, load_cases, load_keys
from benchmark.report import Results, render_markdown, review_status, summarize
from benchmark.scorer import Review, load_config, score_run
from core.records import TABLES_DIR, RecordStore
from core.review_log import LOG_PATH, load_decisions
from core.schemas import CaseInput, Recommendation, System

RUNS_DIR = BENCHMARK_DIR.parent / "runs"


class BenchmarkError(Exception):
    pass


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
    cases_dir: Path = BENCHMARK_DIR / "cases",
    keys_dir: Path = BENCHMARK_DIR / "keys",
    tables_dir: Path = TABLES_DIR,
    decisions_path: Path = LOG_PATH,
    runs_dir: Path = RUNS_DIR,
) -> Results:
    if repeats < 1:
        raise BenchmarkError("repeats must be at least 1")
    config = load_config()
    store = RecordStore.load(tables_dir)
    cases = load_cases(cases_dir)
    if not cases:
        raise BenchmarkError(f"no cases found in {cases_dir}")
    # Check file names only, to fail before a long run without opening any key.
    missing = [c.id for c in cases if not (keys_dir / f"{c.id}.json").exists()]
    if missing:
        raise BenchmarkError(f"no answer key in {keys_dir} for: {', '.join(missing)}")

    reviews = [[review_case(system, case) for case in cases] for _ in range(repeats)]

    keys = load_keys(keys_dir)
    status = review_status(cases, keys, store.all(), config, load_decisions(decisions_path))
    results = summarize(name, config, status, [score_run(r, keys, store, config) for r in reviews])

    output = runs_dir / name
    output.mkdir(parents=True, exist_ok=True)
    text = json.dumps(results.model_dump(mode="json"), indent=2, sort_keys=True)
    (output / "results.json").write_text(text + "\n")
    (output / "report.md").write_text(render_markdown(results))
    return results


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Score a system on the benchmark.")
    parser.add_argument("--system", required=True, help=", ".join(SYSTEMS))
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args(argv)
    try:
        results = run_benchmark(args.system, get_system(args.system), args.repeats)
    except (BenchmarkError, SystemUnavailable) as exc:
        sys.exit(f"error: {exc}")

    rate = results.critical_miss_rate
    label = "PROVISIONAL " if results.review_status.provisional else ""
    failures = sum(c.review.error is not None for r in results.repeats for c in r.cases)
    print(f"{label}score: {results.score_mean:.1f} / 100")
    print(f"critical-miss rate: {'not applicable' if rate is None else f'{rate:.1%}'}")
    if failures:
        print(f"FAILED REVIEWS: {failures}")
    print(f"report: {RUNS_DIR / args.system / 'report.md'}")


if __name__ == "__main__":
    main()
