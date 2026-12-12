# Final comparison (evaluation judge: openai/gpt-5-mini)

## Validation conversations, re-scored

| tutor | overall | math_correctness | scaffolding | misconception | adaptation | success_rate | mean_turns |
|---|---|---|---|---|---|---|---|
| r5_prompt_only start (v0) | 2.50 | 2.53 | 2.28 | 2.60 | 2.60 | 72% | 6.33 |
| r5_prompt_only kept at step 5 (v5) | 2.54 | 2.67 | 2.30 | 2.70 | 2.50 | 58% | 7.32 |
| r5_prompt_only kept at step 6 (v6) | 2.44 | 2.45 | 2.15 | 2.70 | 2.45 | 72% | 6.33 |
| r5_prompt_only kept at step 8 (v8) | 2.59 | 2.77 | 2.17 | 2.87 | 2.55 | 80% | 6.93 |
| r5_combined start (v0) | 2.50 | 2.53 | 2.28 | 2.60 | 2.60 | 72% | 6.33 |
| r5_combined kept at step 2 (v2) | 2.55 | 2.60 | 2.27 | 2.70 | 2.62 | 73% | 7.63 |
| r5_combined kept at step 3 (v3) | 2.44 | 2.33 | 2.27 | 2.67 | 2.48 | 73% | 6.38 |
| r5_combined kept at step 4 (v4) | 2.52 | 2.53 | 2.30 | 2.67 | 2.60 | 70% | 6.62 |
| r5_combined kept at step 5 (v5) | 2.60 | 2.60 | 2.42 | 2.77 | 2.60 | 62% | 7.42 |
| r5_combined kept at step 7 (v7) | 2.72 | 2.92 | 2.33 | 2.85 | 2.78 | 70% | 6.92 |
| r5_code start (v0) | 2.50 | 2.53 | 2.28 | 2.60 | 2.60 | 72% | 6.33 |
| r5_code kept at step 2 (v2) | 2.78 | 3.02 | 2.30 | 2.98 | 2.83 | 87% | 5.67 |
| r5_code kept at step 3 (v3) | 2.67 | 2.93 | 2.20 | 2.88 | 2.67 | 80% | 6.22 |
| r5_code kept at step 4 (v4) | 2.70 | 2.98 | 2.20 | 2.87 | 2.75 | 85% | 5.73 |
| r5_code kept at step 6 (v6) | 2.86 | 3.08 | 2.42 | 3.07 | 2.87 | 83% | 6.02 |

## Held-out scenarios (50, 1 run each)

| tutor | overall | math_correctness | scaffolding | misconception | adaptation | success_rate | mean_turns |
|---|---|---|---|---|---|---|---|
| no tutor | 1.04 | 1.16 | 1.00 | 1.00 | 1.00 | 12% | 9.84 |
| original prompt | 2.21 | 2.00 | 2.02 | 2.48 | 2.36 | 62% | 7.08 |
| r5_prompt_only kept at step 5 (v5) | 2.25 | 2.14 | 2.12 | 2.46 | 2.26 | 54% | 8.30 |
| r5_prompt_only kept at step 6 (v6) | 2.52 | 2.56 | 2.20 | 2.80 | 2.54 | 78% | 6.40 |
| r5_prompt_only kept at step 8 (v8) | 2.37 | 2.44 | 2.10 | 2.54 | 2.40 | 72% | 6.86 |
| r5_combined kept at step 2 (v2) | 2.71 | 2.84 | 2.30 | 2.88 | 2.80 | 74% | 7.48 |
| r5_combined kept at step 3 (v3) | 2.58 | 2.58 | 2.28 | 2.82 | 2.66 | 74% | 6.78 |
| r5_combined kept at step 4 (v4) | 2.63 | 2.76 | 2.26 | 2.86 | 2.64 | 76% | 6.72 |
| r5_combined kept at step 5 (v5) | 2.62 | 2.68 | 2.42 | 2.72 | 2.66 | 72% | 7.38 |
| r5_combined kept at step 7 (v7) | 2.61 | 2.84 | 2.28 | 2.66 | 2.66 | 66% | 7.40 |
| r5_code kept at step 2 (v2) | 2.55 | 2.56 | 2.22 | 2.76 | 2.66 | 80% | 5.92 |
| r5_code kept at step 3 (v3) | 2.54 | 2.66 | 2.26 | 2.66 | 2.58 | 82% | 6.12 |
| r5_code kept at step 4 (v4) | 2.64 | 2.86 | 2.36 | 2.72 | 2.62 | 72% | 6.58 |
| r5_code kept at step 6 (v6) | 2.62 | 2.86 | 2.30 | 2.76 | 2.56 | 74% | 6.66 |

## Held-out results by budget

Each run's best tutor within the budget: held-out overall (minus the original prompt's, paired by problem).

| budget | r5_prompt_only | r5_combined | r5_code |
|---|---|---|---|
| 1 step | v0: 2.21 (+0.00) | v0: 2.21 (+0.00) | v0: 2.21 (+0.00) |
| 2 steps | v0: 2.21 (+0.00) | v2: 2.71 (+0.49) | v2: 2.55 (+0.34) |
| 3 steps | v0: 2.21 (+0.00) | v3: 2.58 (+0.37) | v3: 2.54 (+0.33) |
| 4 steps | v0: 2.21 (+0.00) | v4: 2.63 (+0.41) | v4: 2.64 (+0.42) |
| 5 steps | v5: 2.25 (+0.03) | v5: 2.62 (+0.41) | v4: 2.64 (+0.42) |
| 6 steps | v6: 2.52 (+0.31) | v5: 2.62 (+0.41) | v6: 2.62 (+0.41) |
| 7 steps | v6: 2.52 (+0.31) | v7: 2.61 (+0.40) | v6: 2.62 (+0.41) |
| 8 steps | v8: 2.37 (+0.15) | v7: 2.61 (+0.40) | v6: 2.62 (+0.41) |
| $1 | v0: 2.21 (+0.00) | v0: 2.21 (+0.00) | v0: 2.21 (+0.00) |
| $2 | v0: 2.21 (+0.00) | v0: 2.21 (+0.00) | v0: 2.21 (+0.00) |
| $3 | v0: 2.21 (+0.00) | v2: 2.71 (+0.49) | v2: 2.55 (+0.34) |
| $4 | v0: 2.21 (+0.00) | v3: 2.58 (+0.37) | v3: 2.54 (+0.33) |
| $5 | v5: 2.25 (+0.03) | v4: 2.63 (+0.41) | v4: 2.64 (+0.42) |
| $6 | v6: 2.52 (+0.31) | v5: 2.62 (+0.41) | v4: 2.64 (+0.42) |
| $7 | v6: 2.52 (+0.31) | v5: 2.62 (+0.41) | v6: 2.62 (+0.41) |
| $8 | v8: 2.37 (+0.15) | v7: 2.61 (+0.40) | v6: 2.62 (+0.41) |
| $9 | v8: 2.37 (+0.15) | v7: 2.61 (+0.40) | v6: 2.62 (+0.41) |
