# Held-out tutor ablations (50 problems, 1 seed)

Each variant removes one component. Δ is paired by problem, with its 95% interval; success is the share of problems the student solved.

## combined_v2

| variant | removed | overall | Δ vs full [95%] | Δ vs original prompt [95%] | success |
|---|---|---|---|---|---|
| full | nothing | 2.71 |  | +0.49 [+0.21, +0.77] | 74% |
| keep_verify | setting verify (check_claims) | 2.31 | -0.40 [-0.68, -0.12] | +0.09 [-0.19, +0.37] | 60% |
| keep_diagnose | setting diagnose (focused_question) | 2.23 | -0.47 [-0.76, -0.18] | +0.02 [-0.23, +0.27] | 74% |
| keep_stuck | setting stuck (escalate_hints) | 2.67 | -0.03 [-0.36, +0.30] | +0.46 [+0.21, +0.71] | 64% |
| keep_ending | setting ending (confirm_and_stop) | 2.57 | -0.14 [-0.40, +0.13] | +0.35 [+0.07, +0.64] | 66% |
| keep_tone | setting tone (friendly_specific) | 2.73 | +0.02 [-0.26, +0.30] | +0.51 [+0.22, +0.80] | 66% |

## code_v4

| variant | removed | overall | Δ vs full [95%] | Δ vs original prompt [95%] | success |
|---|---|---|---|---|---|
| full | nothing | 2.64 |  | +0.42 [+0.12, +0.73] | 72% |
| no_diagnosis | first-turn diagnosis call | 2.47 | -0.17 [-0.50, +0.16] | +0.26 [-0.06, +0.57] | 80% |
| no_hint_levels | escalating hints | 2.57 | -0.07 [-0.30, +0.16] | +0.35 [+0.11, +0.60] | 68% |
| no_status | per-turn status block | 2.46 | -0.17 [-0.45, +0.10] | +0.25 [-0.04, +0.54] | 78% |
| no_output_check | output check and redraft | 2.52 | -0.12 [-0.36, +0.12] | +0.30 [+0.04, +0.57] | 80% |
| no_computer_checks | computer checks (arithmetic, skipped step, unsupported numbers) | 2.59 | -0.05 [-0.30, +0.20] | +0.38 [+0.08, +0.67] | 72% |
| prompt_only | all code (PROMPT as an ordinary prompt) | 2.52 | -0.12 [-0.41, +0.17] | +0.30 [+0.03, +0.58] | 88% |
