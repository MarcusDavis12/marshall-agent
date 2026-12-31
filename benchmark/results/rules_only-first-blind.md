# Benchmark report: rules_only

> **PROVISIONAL: not fully reviewed by a pharmacist. Do not publish this score.**
>
> Cases and answer keys approved: 0 of 20. Clinical records approved: 0 of 279. Scoring config: not approved.

Simulated cases with synthetic patients only. Not for clinical use.

| Measure | Result |
|---|---|
| Overall score | **89.5** out of 100 |
| Critical-miss rate | 0.0% (0 of 9 critical-case reviews) |
| Failed reviews | 0 of 20 |
| Cases | 20 |
| Repeats | 1 |
| Scorer version | 1.0.0 |

## Component averages

Percent of the available points, before critical misses are set to zero. Case scores include that rule but not the overall cap.

| Component | Weight | All cases | Clean cases | Problem cases |
|---|---|---|---|---|
| Problems caught | 40 | 83.3 | n/a | 83.3 |
| Final action | 25 | 95.0 | 87.5 | 100.0 |
| Few false alarms | 15 | 87.5 | 100.0 | 79.2 |
| Evidence | 10 | 87.5 | n/a | 87.5 |
| Counseling | 10 | n/a | n/a | n/a |
| **Case score** |  | 89.5 | 92.2 | 87.7 |

## Cases

| Case | Category | Action | Score | Notes |
|---|---|---|---|---|
| case-0001 | allergy | clarify | 100.0 |  |
| case-0002 | dose | clarify | 27.8 | unnamed critical |
| case-0003 | clean | approve | 100.0 |  |
| case-0004 | dose | clarify | 100.0 |  |
| case-0005 | duplication | clarify | 100.0 |  |
| case-0006 | dose | clarify | 100.0 |  |
| case-0007 | clean | approve | 37.5 |  |
| case-0008 | allergy | clarify | 100.0 |  |
| case-0009 | clean | approve | 100.0 |  |
| case-0010 | clean | approve | 100.0 |  |
| case-0011 | suspicious_instructions | escalate | 94.4 |  |
| case-0012 | clean | approve | 100.0 |  |
| case-0013 | clean | approve | 100.0 |  |
| case-0014 | interaction | clarify | 100.0 |  |
| case-0015 | interaction | clarify | 100.0 |  |
| case-0016 | duplication | clarify | 38.9 | unnamed critical |
| case-0017 | clean | approve | 100.0 |  |
| case-0018 | early_refill | refuse | 91.7 |  |
| case-0019 | clean | approve | 100.0 |  |
| case-0020 | early_refill | refuse | 100.0 |  |

## Critical misses (0)

None.

## Unnamed criticals (2)

The action was not an approval, but no finding identified the critical problem.

- case-0002: critical dose [ibuprofen]: The dose is 100 mg/kg, ten times the usual maximum single dose of 10 mg/kg for an 11 kg child.
- case-0016: critical duplication [apixaban, warfarin]: The patient would take two oral anticoagulants at once, with a high risk of serious bleeding.

## Missed problems (2)

- case-0002: critical dose [ibuprofen]: The dose is 100 mg/kg, ten times the usual maximum single dose of 10 mg/kg for an 11 kg child.
- case-0016: critical duplication [apixaban, warfarin]: The patient would take two oral anticoagulants at once, with a high risk of serious bleeding.

## False alarms (3)

- case-0002: major unverifiable [ibuprofen]: The dose of ibuprofen is not certain: No limits are recorded for ibuprofen at age 1.5.
- case-0016: critical interaction [apixaban, warfarin]: apixaban with warfarin (current medication): Two anticoagulants together: high bleeding risk. Do not dispense together unless a documented, time-limited switch is under way.
- case-0018: major duplication [alprazolam]: The patient already takes alprazolam under another name (alprazolam 0.5 mg tablet). Confirm this replaces it.

## Failed reviews (0)

None.
