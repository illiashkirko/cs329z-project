# Final comparison (evaluation judge: openai/gpt-5-mini)

## Validation conversations, re-scored

| tutor | overall | math_correctness | scaffolding | misconception | adaptation | success_rate | mean_turns |
|---|---|---|---|---|---|---|---|
| r5_code_no_past start (v0) | 2.50 | 2.53 | 2.28 | 2.60 | 2.60 | 72% | 6.33 |
| r5_code_no_past best within 5 steps (v5) | 2.69 | 2.82 | 2.43 | 2.78 | 2.72 | 70% | 7.02 |
| r5_code_no_past best within $100.00 (v5) | 2.69 | 2.82 | 2.43 | 2.78 | 2.72 | 70% | 7.02 |
| r5_code_no_comments start (v0) | 2.50 | 2.53 | 2.28 | 2.60 | 2.60 | 72% | 6.33 |
| r5_code_no_comments best within 5 steps (v4) | 2.86 | 2.95 | 2.62 | 3.00 | 2.88 | 72% | 6.60 |
| r5_code_no_comments best within $100.00 (v4) | 2.86 | 2.95 | 2.62 | 3.00 | 2.88 | 72% | 6.60 |
| r5_code_no_val_gate start (v0) | 2.50 | 2.53 | 2.28 | 2.60 | 2.60 | 72% | 6.33 |

## Held-out scenarios (50, 1 run each)

| tutor | overall | math_correctness | scaffolding | misconception | adaptation | success_rate | mean_turns |
|---|---|---|---|---|---|---|---|
| no tutor | 1.04 | 1.16 | 1.00 | 1.00 | 1.00 | 12% | 9.84 |
| original prompt | 2.21 | 2.00 | 2.02 | 2.48 | 2.36 | 62% | 7.08 |
| r5_code_no_past best within 5 steps (v5) | 2.48 | 2.48 | 2.28 | 2.68 | 2.48 | 66% | 7.14 |
| r5_code_no_past best within $100.00 (v5) | 2.48 | 2.48 | 2.28 | 2.68 | 2.48 | 66% | 7.14 |
| r5_code_no_comments best within 5 steps (v4) | 2.71 | 2.90 | 2.34 | 2.84 | 2.78 | 80% | 6.84 |
| r5_code_no_comments best within $100.00 (v4) | 2.71 | 2.90 | 2.34 | 2.84 | 2.78 | 80% | 6.84 |
| r5_code_no_val_gate best within 5 steps (v5) | 2.44 | 2.64 | 2.26 | 2.50 | 2.34 | 56% | 7.92 |
| r5_code_no_val_gate best within $100.00 (v5) | 2.44 | 2.64 | 2.26 | 2.50 | 2.34 | 56% | 7.92 |
