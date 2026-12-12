# Analysis of the runs

Validation scores from the optimization judge.

## Proposals

| run | steps | kept | not kept | wasted (failed checks) | code retries used |
|---|---|---|---|---|---|
| r5_prompt_only | 8 | 3 | 5 | 0 | 0 |
| r5_combined | 8 | 5 | 3 | 0 | 0 |
| r5_code | 8 | 4 | 4 | 0 | 0 |

## What each proposal changed on validation

Each row is a proposal's validation metrics minus those of the tutor it was compared with (vs).

### r5_prompt_only

| step | kept | vs | Δ overall | Δ math_correctness | Δ scaffolding | Δ misconception | Δ adaptation | Δ success | Δ words per tutor message |
|---|---|---|---|---|---|---|---|---|---|
| 1 | no | v0 | -0.13 | -0.10 | -0.07 | -0.23 | -0.13 | -7% | -5 |
| 2 | no | v0 | -0.01 | -0.20 | +0.22 | +0.05 | -0.12 | +3% | -5 |
| 3 | no | v0 | -0.04 | -0.08 | -0.10 | -0.03 | +0.05 | +10% | +1 |
| 4 | no | v0 | -0.12 | -0.27 | +0.03 | -0.12 | -0.15 | +8% | -6 |
| 5 | yes | v0 | +0.12 | +0.22 | +0.12 | +0.08 | +0.07 | -13% | -7 |
| 6 | yes | v5 | +0.04 | +0.08 | -0.10 | +0.05 | +0.13 | +3% | +33 |
| 7 | no | v6 | -0.22 | -0.18 | -0.23 | -0.20 | -0.27 | +2% | +5 |
| 8 | yes | v6 | +0.31 | +0.53 | +0.10 | +0.37 | +0.23 | +12% | -6 |

### r5_combined

| step | kept | vs | Δ overall | Δ math_correctness | Δ scaffolding | Δ misconception | Δ adaptation | Δ success | Δ words per tutor message |
|---|---|---|---|---|---|---|---|---|---|
| 1 | no | v0 | -0.13 | -0.10 | -0.07 | -0.23 | -0.13 | -7% | -5 |
| 2 | yes | v0 | +0.04 | +0.02 | +0.03 | +0.00 | +0.10 | +5% | -6 |
| 3 | yes | v2 | +0.14 | +0.10 | +0.12 | +0.17 | +0.17 | +20% | +7 |
| 4 | yes | v3 | +0.03 | +0.18 | +0.08 | -0.12 | -0.03 | -3% | +0 |
| 5 | yes | v4 | +0.19 | +0.32 | +0.20 | +0.13 | +0.10 | -10% | -10 |
| 6 | no | v5 | -0.07 | -0.05 | -0.08 | -0.03 | -0.13 | -2% | +3 |
| 7 | yes | v5 | +0.05 | +0.17 | -0.03 | -0.05 | +0.12 | +2% | -1 |
| 8 | no | v7 | -0.19 | -0.40 | -0.13 | -0.15 | -0.08 | +17% | +8 |

### r5_code

| step | kept | vs | Δ overall | Δ math_correctness | Δ scaffolding | Δ misconception | Δ adaptation | Δ success | Δ words per tutor message |
|---|---|---|---|---|---|---|---|---|---|
| 1 | no | v0 | -0.06 | +0.15 | -0.03 | -0.08 | -0.27 | -5% | -2 |
| 2 | yes | v0 | +0.43 | +0.72 | +0.23 | +0.42 | +0.37 | +12% | +10 |
| 3 | yes | v2 | +0.11 | +0.25 | -0.02 | +0.13 | +0.08 | -3% | -15 |
| 4 | yes | v3 | +0.11 | +0.28 | -0.10 | +0.10 | +0.15 | +5% | +7 |
| 5 | no | v4 | -0.19 | -0.37 | -0.10 | -0.12 | -0.17 | +2% | +2 |
| 6 | yes | v4 | +0.23 | +0.18 | +0.17 | +0.25 | +0.30 | +0% | -16 |
| 7 | no | v6 | -0.07 | -0.10 | -0.08 | +0.00 | -0.08 | +5% | -2 |
| 8 | no | v6 | -0.07 | +0.08 | -0.03 | -0.10 | -0.23 | -12% | -2 |

## Repeated evaluations of the same tutor

The same tutor on the same problems, rerun at each step while it stayed the current tutor: on the 30 optimization problems, and on the validation problems in runs that rerun the current tutor.

| run | split | tutor | evaluations | mean overall | SD | min | max | mean success |
|---|---|---|---|---|---|---|---|---|
| r5_prompt_only | val | v0 | 6 | 2.39 | 0.08 | 2.30 | 2.50 | 67% |
| r5_prompt_only | val | v6 | 2 | 2.42 | 0.20 | 2.28 | 2.56 | 70% |
| r5_combined | val | v0 | 3 | 2.48 | 0.05 | 2.42 | 2.51 | 71% |
| r5_combined | val | v5 | 2 | 2.71 | 0.05 | 2.67 | 2.75 | 70% |
| r5_code | val | v0 | 3 | 2.43 | 0.08 | 2.35 | 2.50 | 73% |
| r5_code | val | v4 | 2 | 2.73 | 0.13 | 2.63 | 2.82 | 86% |
| r5_code | val | v6 | 2 | 2.79 | 0.01 | 2.78 | 2.80 | 78% |

## Tokens and dollars per agent

Over every evaluation of the run, baseline included.

| run | tutor: tokens | tutor: $ | student: tokens | student: $ | judge: tokens | judge: $ | claude: tokens | claude: $ | total $ | $ per step |
|---|---|---|---|---|---|---|---|---|---|---|
| r5_prompt_only | 11,303,973 | 0.24 | 13,849,015 | 5.21 | 2,623,460 | 1.68 | 482,631 | 1.06 | 8.18 | 0.98 |
| r5_combined | 11,413,633 | 0.24 | 13,484,167 | 4.96 | 2,502,941 | 1.63 | 678,143 | 1.54 | 8.37 | 1.01 |
| r5_code | 11,446,306 | 0.25 | 12,089,231 | 4.59 | 2,472,197 | 1.65 | 714,812 | 1.91 | 8.40 | 1.01 |

## Code tutors: r5_code

Measured in each tutor's val conversations; a message stored without hidden calls made one call.

| version | kept | tutor-model calls per turn: mean | max | uses `state` | crashed conversations | lines |
|---|---|---|---|---|---|---|
| v0 | yes | 1.00 | 1 | no | 0 | 9 |
| v1 | no | 2.00 | 2 | yes | 0 | 118 |
| v2 | yes | 1.21 | 2 | yes | 0 | 131 |
| v3 | yes | 1.17 | 2 | yes | 0 | 195 |
| v4 | yes | 1.25 | 3 | yes | 0 | 225 |
| v5 | no | 1.28 | 3 | yes | 0 | 224 |
| v6 | yes | 1.19 | 3 | yes | 0 | 238 |
| v7 | no | 1.19 | 3 | yes | 0 | 269 |
| v8 | no | 2.59 | 3 | yes | 0 | 263 |

## Held-out: each tutor against the original prompt

Evaluation judge, usual student, one conversation per problem; the interval is over problems, paired.

| tutor | Δ overall vs the original prompt | 95% interval | problems | Δ success |
|---|---|---|---|---|
| no_tutor | -1.18 | -1.38 to -0.97 | 50 | -50% |
| r5_code_no_comments_v4 | +0.50 | +0.25 to +0.75 | 50 | +18% |
| r5_code_no_past_v5 | +0.27 | -0.07 to +0.60 | 50 | +4% |
| r5_code_no_val_gate_v5 | +0.22 | -0.09 to +0.53 | 50 | -6% |
| r5_code_v2 | +0.34 | +0.03 to +0.64 | 50 | +18% |
| r5_code_v3 | +0.33 | +0.04 to +0.61 | 50 | +20% |
| r5_code_v4 | +0.42 | +0.12 to +0.73 | 50 | +10% |
| r5_code_v6 | +0.41 | +0.16 to +0.65 | 50 | +12% |
| r5_combined_v2 | +0.49 | +0.21 to +0.77 | 50 | +12% |
| r5_combined_v3 | +0.37 | +0.10 to +0.64 | 50 | +12% |
| r5_combined_v4 | +0.41 | +0.15 to +0.68 | 50 | +14% |
| r5_combined_v5 | +0.41 | +0.13 to +0.68 | 50 | +10% |
| r5_combined_v7 | +0.40 | +0.11 to +0.68 | 50 | +4% |
| r5_prompt_only_v5 | +0.03 | -0.24 to +0.30 | 50 | -8% |
| r5_prompt_only_v6 | +0.31 | +0.06 to +0.56 | 50 | +16% |
| r5_prompt_only_v8 | +0.15 | -0.11 to +0.42 | 50 | +10% |
