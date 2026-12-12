| Optimizer | Judge score | Δ vs full | Success |
|---|---|---|---|
| Full optimizer | 2.64 |  | 72% |
| No memory | 2.48 | -0.16 | 66% |
| No judge comments | 2.71 | +0.07 | 80% |
| No validation gate | 2.44 | -0.20 | 56% |

Held-out (50 problems): the best tutor within 5 steps of the code-mode optimizer, full or with one part removed (one run each). No memory: Claude doesn't see its earlier proposals and their scores. No judge comments: it sees the scores and transcripts but not the judge's written comments. No validation gate: every candidate that passes the code checks is kept, without validation. Judge score = overall judge score; Δ vs full = change against the full optimizer's tutor, paired by problem; success = share of students who reached the correct answer.
