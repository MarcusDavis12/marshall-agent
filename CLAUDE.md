# Community Pharmacist Agent

Simulated pharmacy agent and benchmark. Synthetic patients only, not for clinical use.

## Commands

- `uv run pytest`
- `uv run ruff check .` and `uv run ruff format .`

## Rules

- `core/` holds the shared contracts. Do not change them as a side effect of other work.
- Nothing under `agent/`, `tools/` or `rules/` may import from `benchmark/` or read its files.
- Never write to `review/decisions.jsonl` or imply that a pharmacist approved something. Only the
  user records decisions, through `benchmark/review.py`.
- Never invent a clinical source, set ID, RxCUI or quote. If a fact can't be sourced, leave the
  record out and say so.
- An incomplete check is never a pass: return an `unverifiable` finding, not silence.
- Use the case's `as_of` date, never the real clock. Runs and tests must work offline.
- No real patient data and no employer data.
