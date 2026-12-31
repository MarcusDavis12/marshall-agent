# Stress test, round 1

120 prescriptions (60 dangerous, 60 ordinary) written by an agent before it read the rules, and run
once on commit 33377d7. Expected results were fixed before the run. No pharmacist has reviewed them.

- Dangerous prescriptions approved: 5 of 60
- Ordinary prescriptions stopped: 25 of 60, of which 6 were for drugs outside the drug table

These failures have since been used to fix the rules, so later runs on this set are regression
checks, not fresh results. IDs are local to this folder and unrelated to `benchmark/cases`.
