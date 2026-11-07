# Self-improving AI math tutor (CS 329Z)

An improvement agent (Claude Sonnet) repeatedly edits a small tutor (Llama 3.1 8B). The tutor
talks with simulated students built from MathDial misconceptions, and an LLM judge grades
each conversation. We compare how much the agent may change, at the same budget of
optimization steps:

- **prompt-only**: rewrite the tutor's whole system prompt
- **constrained**: pick one value for each of five teaching settings (hint timing, question
  style, error approach, examples, praise); each value adds a fixed sentence to the prompt

## Try it without API credits

```bash
pip install -r requirements.txt
python -m src.demo     # replay two real saved runs and open an interactive viewer
python -m pytest       # the whole pipeline with a fake LLM (25 tests)
```

`python -m src.demo` takes about a second and needs no API key:

1. **Replay.** It reruns the real improvement loop on the two saved runs in `examples/`
   (prompt-only and constrained, 3 steps each) with every API call blocked, so each
   conversation, judge score and Claude reply comes from the saved files. For each step it
   prints the current tutor's score, the first line of Claude's diagnosis, the change Claude
   made, the candidate's validation score and whether it was kept.
2. **Viewer.** It then writes `examples/viewer.html` and opens it in the browser (use
   `--no-open` to skip that). For each run, the viewer shows:
   - the validation score after each step;
   - each step's full analysis by Claude, and the prompt or settings it proposed;
   - any of the 30 validation problems, with two tutor versions side by side: the full
     conversations, the judge's scores and comments, and whether the student solved it.

To replay a single run in the terminal with the loop's own output:
`python -m src.loop --run-dir examples/constrained --mode constrained --replay`.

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

# 2. Final comparison on held-out problems, scored by the evaluation judge (about $1.50)
python -m src.heldout --runs prompt_only constrained

# 3. Spending so far
python -m src.llm
```

- Each step runs the current tutor on the optimization problems, asks the agent for one
  candidate, and runs the candidate on the optimization and validation problems. The
  candidate is kept only if its validation score beats the current tutor's by more than
  `ACCEPT_THRESHOLD`.
- Every step makes the same calls in both modes, so the step budget is a fair comparison.
- Rerunning a command resumes: finished evaluations and agent replies are reused.
  Add `--replay` to rerun a finished run with all API calls blocked.
- Step 2 writes `runs/final/summary.md`. It compares the no-tutor baseline, the original
  prompt and each run's best tutor.

To score a single prompt: `python -m src.evaluate --prompt <file> --split val --out <file.jsonl>`.

## Settings

All settings are in `src/config.py`:

| Setting | Meaning |
|---|---|
| `STEP_BUDGET` | optimization steps per run (3), the same for every mode |
| `ACCEPT_THRESHOLD` | how much a candidate must beat the current tutor by (0.07) |
| `*_MODEL`, `*_TEMPERATURE` | models and temperatures |
| `SPLIT_SIZES`, `MAX_TURNS` | data split sizes, turns per conversation |
| `MAX_WORKERS` | conversations run in parallel (30) |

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
| `src/demo.py`, `src/viewer_template.html` | the free demo: offline replay and the interactive viewer |
| `src/report.py` | plots and tables for one run (`--run-id`) |
| `src/data.py` | MathDial scenarios, splits, answer parsing |
| `src/llm.py` | OpenRouter client, cost ledger, budget stop |
| `src/config.py` | all settings |

Outputs go to `runs/` (gitignored). `examples/` holds the two saved runs used by the demo.
