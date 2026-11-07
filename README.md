# Self-improving AI math tutor (CS 329Z)

An improvement agent (Claude Sonnet) repeatedly edits a small tutor (Llama 3.1 8B). The tutor
talks with simulated students built from MathDial misconceptions, and an LLM judge grades
each conversation. We compare how much the agent may change, at the same budget of
optimization steps:

- **prompt-only**: rewrite the tutor's whole system prompt
- **constrained**: pick values for a fixed set of prompt settings

## Try it without API credits

```bash
pip install -r requirements.txt
python -m pytest                                      # full pipeline with a fake LLM
python -m src.report --run-dir examples/prompt_only   # report for a saved run
```

The report is written to `examples/prompt_only/report/`:

| File | Contents |
|---|---|
| `summary.md` | scores for every evaluation in the run |
| `val_curve.png` | validation score after each step |
| `prompt_diff.md` | the first accepted prompt change, with the agent's analysis |
| `examples.md` | a good and a bad transcript |

## Setup for real runs

1. Copy `.env.example` to `.env` and set `OPENROUTER_API_KEY`.
   `CS329Z_BUDGET_USD` (default 25) stops all API calls once total spending reaches it.
2. The data splits are already in `data/splits/` (30 optimization, 30 validation,
   50 held-out problems). To rebuild them: `python -m src.data --force`.

## Run the full evaluation

```bash
# 1. Optimization runs, one per mode (3 steps each, about $1.30 per run)
python -m src.loop --run-id prompt_only --mode prompt_only
python -m src.loop --run-id constrained --mode constrained

# 2. Report for each run (no API calls)
python -m src.report --run-id prompt_only
python -m src.report --run-id constrained

# 3. Final comparison on held-out problems, scored by the evaluation judge (about $1.50)
python -m src.heldout --runs prompt_only constrained

# 4. Spending so far
python -m src.llm
```

- Each step runs the current tutor on the optimization problems, asks the agent for one
  candidate, and runs the candidate on the optimization and validation problems. The
  candidate is kept only if its validation score beats the current tutor's by more than
  `ACCEPT_THRESHOLD`.
- Every step makes the same calls in both modes, so the step budget is a fair comparison.
- Rerunning a command resumes: finished evaluations and agent replies are reused.
- Step 3 writes `runs/final/summary.md`. It compares the no-tutor baseline, the original
  prompt and each run's best tutor.

To score a single prompt: `python -m src.evaluate --prompt <file> --split val --out <file.jsonl>`.

## Settings

All settings are in `src/config.py`:

| Setting | Meaning |
|---|---|
| `STEP_BUDGET` | optimization steps per run (3), the same for every mode |
| `ACCEPT_THRESHOLD` | how much a candidate must beat the current tutor by (0.07) |
| `MAX_SETTING_CHANGES` | settings a constrained candidate may change (2) |
| `*_MODEL`, `*_TEMPERATURE` | models and temperatures |
| `SPLIT_SIZES`, `MAX_TURNS` | data split sizes, turns per conversation |

Prompts are in `prompts/`: the student and judge are shared by both modes, and
`prompts/prompt_only/` and `prompts/constrained/` hold each mode's tutor and agent prompts.

## Code

| File | Role |
|---|---|
| `src/loop.py` | the improvement loop (entry point) |
| `src/prompt_only.py`, `src/constrained.py` | the two modes: starting tutor, tutor → prompt, agent call |
| `src/improver.py` | shared agent code: builds the agent's input, calls Claude |
| `src/conversation.py` | tutor and student replies, one full conversation |
| `src/evaluate.py` | the judge; runs a prompt on a split |
| `src/heldout.py` | final held-out comparison |
| `src/report.py` | run report |
| `src/data.py` | MathDial scenarios, splits, answer parsing |
| `src/llm.py` | OpenRouter client, cost ledger, budget stop |
| `src/config.py` | all settings |

Outputs go to `runs/` (gitignored).
