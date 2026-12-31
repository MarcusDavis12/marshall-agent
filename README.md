# Community Pharmacist Agent

An AI agent that works a simulated community pharmacy counter, and a benchmark that scores how good a pharmacist it is.

Given a synthetic prescription and patient profile, it checks for problems and recommends an action with evidence. A human pharmacist makes the final call.

> **Not for clinical use.** This is a software engineering capstone that uses synthetic patients only. Do not use it to make decisions about real prescriptions or real people.

## Why

A community pharmacist checks each prescription against the patient's allergies, other medicines, age, kidney function and refill history, often from messy records. Missing a dangerous problem can hurt someone. Stopping every prescription "to be safe" is no help either, because real warnings get lost among false ones.

This project explores how well software can do that check, and measures both kinds of mistake.

## Status

In development. The rules-based system and the benchmark work today. The AI agent is not built yet.

| Part | State |
|---|---|
| Benchmark: 60 synthetic cases, scorer and reports | Working |
| Clinical tables: 154 drugs, 554 interactions, dose limits and contraindications | Working, awaiting pharmacist review |
| Drug tools and rules-based safety checks | Working |
| Pharmacist review tool | Working |
| AI agent using Claude | Not started |
| Web page for reviewing recommendations | Not started |

**There are no published results yet.** Scores stay provisional until a licensed pharmacist has approved the cases, answer keys, clinical tables and scoring.

## Quick start

You need [uv](https://docs.astral.sh/uv/), which also installs Python 3.13 if you don't have it. After setup, everything runs offline, with no API key.

```bash
uv sync
uv run python -m benchmark.runner --system rules_only
```

This runs the rules on all 60 cases, prints a score and writes a full report to `runs/rules_only/report.md`.

### Check a prescription

Save this as `example.py` in the project folder and run `uv run python example.py`:

```python
from core.schemas import CaseInput
from rules.system import RulesOnlySystem

case = CaseInput.model_validate(
    {
        "id": "case-9001",
        "as_of": "2026-01-15",
        "patient": {
            "age": 68,
            "current_medications": [{"drug": "warfarin 5 mg tablet"}],
        },
        "prescription": {
            "drug": "Bactrim DS",
            "directions": "Take 1 tablet by mouth twice daily for 7 days",
            "quantity": 14,
            "refills": 0,
            "date_written": "2026-01-15",
        },
    }
)

result = RulesOnlySystem().review(case)
print(result.action.value)
for finding in result.findings:
    print(finding.severity.value, finding.type.value, finding.description)
```

It recommends `clarify`, because Bactrim can raise the bleeding risk of warfarin. `core/schemas.py` lists every field a case can have.

### Other commands

| Command | What it does |
|---|---|
| `uv run python -m benchmark.runner --system approve_everything` | Score a deliberately bad system, for comparison |
| `uv run python -m benchmark.runner --system rules_only --set hard` | Score only the 40 harder cases (or `--set basic` for the other 20) |
| `uv run python -m benchmark.review --status` | Show what still needs pharmacist review |
| `uv run python -m benchmark.review` | Review items one at a time, for pharmacists (macOS or Linux) |
| `uv run pytest` | Run the tests |

## How it works

1. **Read** the prescription and patient profile in a strict format.
2. **Identify** each drug, including brand names and combination products.
3. **Check** allergies, dose, interactions, duplicates, refill timing, contraindications, unclear directions, and notes that try to steer the reviewer.
4. **Recommend** one action, with each finding linked to its source where one exists.

| Action | Meaning |
|---|---|
| `approve` | No significant problem found |
| `counsel_and_approve` | Appropriate, but the patient needs specific advice |
| `clarify` | The prescriber must answer a question first |
| `refuse` | Should not be filled as written |
| `escalate` | Needs a human pharmacist's judgment now |

If a check that matters can't be completed, the system says so instead of approving.

## How scoring works

Each case is scored out of 100, and the overall score is the average.

| Component | Points |
|---|---|
| Problems caught, weighted by severity | 40 |
| Correct final action | 25 |
| Few false alarms | 15 |
| Findings supported by cited evidence | 10 |
| Counseling quality (not graded yet) | 10 |

- **Dangerous approvals cap the score.** Approving a prescription with a critical problem scores 0 for that case and limits the overall score to 50.
- **Flagging everything doesn't work.** About 40% of cases have no problem, and more than two false alarms on a case halves the points for problems caught.
- **Parts that don't apply are left out,** and the rest are rescaled to 100.
- **The answer key is kept from the system being tested,** and case IDs don't hint at the answer.

The weights are in `benchmark/config.toml`.

## Data

| Need | Source |
|---|---|
| Drug names and IDs | [RxNorm](https://lhncbc.nlm.nih.gov/RxNav/APIs/RxNormAPIs.html) |
| Doses, interactions and contraindications | FDA drug labels, through openFDA and DailyMed |
| Controlled-substance refill rules | Federal regulations (eCFR) |
| Patients and prescriptions | Synthetic, written for this project |

Label-based rows quote the text they rely on. Severity ratings and some thresholds are the project's own judgment, and are waiting for pharmacist review.

The project uses no real patient data and no employer data.

## Project layout

```text
benchmark/  cases, answer keys, scorer, reports, review tool
core/       shared formats, clinical records, audit log
data/       clinical tables and saved label excerpts
rules/      safety checks
tools/      drug lookup, dose, interaction and refill tools
tests/      tests
```

## Limits

- **"No problem found" does not mean safe.** The tables cover common drugs and serious problems, not everything.
- **Answer keys can be wrong,** which is why a pharmacist has to approve them.
- **Synthetic cases are not practice.** A high score would not show that the system is safe in a real pharmacy.
- **Real-world use would need legal review,** including of FDA's [clinical decision support guidance](https://www.fda.gov/regulatory-information/search-fda-guidance-documents/clinical-decision-support-software).

## Related work

- [RxBench](https://arxiv.org/abs/2512.02024): compares LLMs with clinical pharmacists on prescription review
- [Rx Strategist](https://arxiv.org/abs/2409.03440): prescription verification using a multi-stage LLM agent system
- [LLM decision support across 16 clinical specialties](https://pmc.ncbi.nlm.nih.gov/articles/PMC12629785): compares pharmacist, LLM, and the two together
