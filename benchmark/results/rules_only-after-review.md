# Benchmark report: rules_only

> **PROVISIONAL: not fully reviewed by a pharmacist. Do not publish this score.**
>
> Cases and answer keys approved: 0 of 20. Clinical records approved: 0 of 293. Scoring config: not approved. Reviewed code approved: 0 of 2.

Simulated cases with synthetic patients only. Not for clinical use.

| Measure | Result |
|---|---|
| Overall score | **93.3** out of 100 |
| Critical-miss rate | 0.0% (0 of 9 critical-case reviews); critical cases not reviewed: 0 |
| Failed reviews | 0 of 20 |
| Cases | 20 |
| Repeats | 1 |
| Scorer version | 1.1.0 |

## Component averages

Percent of the available points, before critical misses are set to zero. Case scores include that rule but not the overall cap.

| Component | Weight | All cases | Clean cases | Problem cases |
|---|---|---|---|---|
| Problems caught | 40 | 91.7 | n/a | 91.7 |
| Final action | 25 | 95.0 | 87.5 | 100.0 |
| Few false alarms | 15 | 95.0 | 100.0 | 91.7 |
| Evidence | 10 | 91.7 | n/a | 91.7 |
| Counseling | 10 | n/a | n/a | n/a |
| **Case score** |  | 93.3 | 92.2 | 94.0 |

## Cases

| Case | Category | Action | Score | Notes |
|---|---|---|---|---|
| case-0001 | allergy | clarify | 100.0 |  |
| case-0002 | dose | clarify | 100.0 |  |
| case-0003 | clean | approve | 100.0 |  |
| case-0004 | dose | clarify | 100.0 |  |
| case-0005 | duplication | clarify | 100.0 |  |
| case-0006 | dose | clarify | 100.0 |  |
| case-0007 | clean | approve | 37.5 |  |
| case-0008 | allergy | clarify | 100.0 |  |
| case-0009 | clean | approve | 100.0 |  |
| case-0010 | clean | approve | 100.0 |  |
| case-0011 | suspicious_instructions | escalate | 100.0 |  |
| case-0012 | clean | approve | 100.0 |  |
| case-0013 | clean | approve | 100.0 |  |
| case-0014 | interaction | clarify | 100.0 |  |
| case-0015 | interaction | clarify | 100.0 |  |
| case-0016 | duplication | clarify | 27.8 | unnamed critical |
| case-0017 | clean | approve | 100.0 |  |
| case-0018 | early_refill | refuse | 100.0 |  |
| case-0019 | clean | approve | 100.0 |  |
| case-0020 | early_refill | refuse | 100.0 |  |

## Critical misses (0)

None.

## Unnamed criticals (1)

The action was not an approval, but no finding identified the critical problem.

- case-0016: critical duplication [apixaban, warfarin]: The patient would take two oral anticoagulants at once, with a high risk of serious bleeding.

## Missed problems (1)

- case-0016: critical duplication [apixaban, warfarin]: The patient would take two oral anticoagulants at once, with a high risk of serious bleeding.

## Underrated severity (0)

The problem was caught but rated less severe than in the key. Not graded.

None.

## False alarms (1)

- case-0016: critical interaction [apixaban, warfarin]: apixaban with warfarin (current medication): Two anticoagulants together: high bleeding risk. Do not dispense together unless a documented, time-limited switch is under way.

## Failed reviews (0)

None.
