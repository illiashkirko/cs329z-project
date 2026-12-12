# Self-improving AI math tutor (CS 329Z)

An improvement agent (Claude Sonnet 5.5) repeatedly edits a small tutor (Llama 3.1 8B). The
tutor talks with simulated students (Gemini 3.5 Flash-Lite) built from MathDial
misconceptions, and an LLM judge (GPT-5-mini) grades each conversation on four rubric
dimensions. We compare how much the agent may change, under the same budget of optimization
steps and the same budget of money:

- **prompt-only** (Free): Claude rewrites the tutor's whole system prompt.
- **code**: Claude rewrites the tutor's Python file: its prompt and its per-turn workflow, with
  up to 3 tutor-model calls per turn and a `state` dict as memory across turns.
- **combined** (EM): free prompt rewrites (E-steps) alternate with settings steps (M-steps).
  In a settings step, Claude turns the rewrite just before it into a few settings of its own
  design (the current prompt with slots, where every setting's "keep" value gives back the
  current prompt), then picks one value per setting.

All three start from the same tutor (the original prompt, one model call per turn) and run 8
optimization steps. The best tutor within each step budget and money budget is then tested on
50 held-out problems.

## Quick start

Requires Python 3.10 (tested with 3.10.19). Every command runs from the project folder.

```bash
pip install -r requirements.txt
```

### 1. Without an API key (free, under a minute)

```bash
python -m pytest        # the whole pipeline with a fake LLM (61 tests, ~10 s)
python -m src.demo      # replay the paper's three runs with every API call blocked (~5 s)
python -m src.figures   # rebuild the paper's tables and figures from the saved results
```

`python -m src.demo` reruns the real improvement loop on the saved runs (`runs/r5_prompt_only`,
`runs/r5_combined`, `runs/r5_code`). Every API call is blocked, so every conversation, judge
score and Claude reply comes from the saved files, and every keep decision is made again: the
replay reproduces the paper's runs exactly. For each step it prints the current tutor's score,
the first line of Claude's diagnosis, the change Claude made, the candidate's validation score
and whether it was kept. It then writes `runs/viewer.html` and opens it (`--no-open` skips
that): per run, the validation score after each step, Claude's full analysis and proposal at
each step, and 30 validation problems with any two tutor versions side by side.
`python -m src.figures` rewrites `report/figures/` with the same files that are committed.

### 2. A quick experiment with an API key (about $0.20, a few minutes)

Copy `.env.example` to `.env` and set `OPENROUTER_API_KEY` (an [OpenRouter](https://openrouter.ai)
key). `CS329Z_BUDGET_USD` in `.env` stops all API calls once total spending (logged in
`runs/ledger.jsonl`) reaches it.

```bash
# (a) The original tutor and the best tutor the agent found (combined v2) on the same
#     10 held-out problems (~$0.05 each). Each prints the mean judge score and student success.
python -m src.evaluate --prompt prompts/prompt_only/tutor_v0.txt --split heldout --limit 10 \
    --out runs/quick/original_prompt.jsonl
python -m src.evaluate --prompt runs/r5_combined/prompts/v2.txt --split heldout --limit 10 \
    --out runs/quick/combined_v2.jsonl

# (b) The improvement loop end to end: one code-mode step on the first 3 problems of each
#     split (~$0.10). Prints the baseline, the candidate's validation score and the keep
#     decision; Claude's reply is in runs/quick_loop/improver_iter1.txt, its code in prompts/v1.py.
python -m src.loop --run-id quick_loop --mode code --steps 1 --limit 3
```

On these 10 problems, the paper's saved results (`runs/final_r5/heldout_*.jsonl`) give the
original prompt 2.35 (student success 80%) and combined v2 3.08 (90%). Every tutor and student
call uses a fixed seed and the judge runs at temperature 0, but hosted models are not bitwise
deterministic, so a fresh run gives somewhat different numbers. Add `--show` to an evaluate
command to print each conversation with the judge's scores and comment. Any saved tutor runs
the same way: `runs/r5_<mode>/prompts/v<N>.txt` (prompt-only and combined) or `.py` (code);
`--prompt none` is the no-tutor baseline. Rerunning a command reuses its output file instead of
calling the API again; use a new `--out` or `--run-id` to run it afresh.

## Reproducing the paper

### Tables and figures from the saved results (no API key)

The paper's runs and held-out results are included: `runs/r5_prompt_only`, `runs/r5_combined`,
`runs/r5_code`, the optimizer ablations `runs/r5_code_no_*`, and `runs/final_r5`. These commands
rebuild every table and figure from them without any API call (the outputs are identical to
the committed files):

```bash
python -m src.heldout --runs r5_prompt_only r5_combined r5_code --out final_r5 --all-current
python -m src.budgets --runs r5_prompt_only r5_combined r5_code --out final_r5
python -m src.budgets --runs r5_prompt_only r5_combined r5_code --out final_r5 \
    --steps 8 --money 9 --name budgets_full
python -m src.analysis --runs r5_prompt_only r5_combined r5_code --out final_r5
python -m src.heldout --runs r5_code_no_past r5_code_no_comments r5_code_no_val_gate \
    --out final_r5 --steps 5 --money 100 --summary optimizer_ablations_summary.md
python -m src.tutor_ablations
python -m src.figures
python -m src.loop --run-id r5_code --mode code --replay   # replay one run's decisions
```

| Output | Contents |
|---|---|
| `runs/final_r5/summary.md` | held-out results of every kept tutor, and of each mode's pick at every budget |
| `runs/final_r5/budgets.md`, `budgets_full.md` (+ `.png`) | the picks at 5 steps and $5, and at 8 steps and $9 |
| `runs/final_r5/analysis.md` | keeps, repeated evaluations (noise), costs per agent, code tutors' calls, held-out intervals |
| `runs/final_r5/optimizer_ablations_summary.md` | optimizer ablations on held-out |
| `runs/final_r5/tutor_ablations/tutor_ablations.md` | tutor ablations on held-out |
| `report/figures/` | the paper's figures (`fig_*.png`) and tables (`tab_*.md`, `tab_*.tex`) |

Any run replays the same way (`--mode` is the run's mode: `prompt_only`, `combined` or `code`).

### From scratch (about $30 in API calls)

```bash
python -m src.loop --run-id my_prompt_only --mode prompt_only           # 8 steps
python -m src.loop --run-id my_code --mode code --start-from my_prompt_only
python -m src.combined --from my_prompt_only --run-id my_combined       # shares step 1 (E)
python -m src.loop --run-id my_combined --mode combined
python -m src.heldout --runs my_prompt_only my_combined my_code --out my_final --all-current
python -m src.budgets --runs my_prompt_only my_combined my_code --out my_final
python -m src.analysis --runs my_prompt_only my_combined my_code --out my_final
# optimizer ablations (about $12): 5 code steps each, one part of the optimizer removed
python -m src.loop --run-id my_code_no_past --mode code --steps 5 --ablation no_past --copy-steps-from my_code
python -m src.loop --run-id my_code_no_val_gate --mode code --steps 5 --ablation no_val_gate --copy-steps-from my_code
python -m src.loop --run-id my_code_no_comments --mode code --steps 5 --ablation no_comments --start-from my_code
python -m src.heldout --runs my_code_no_past my_code_no_comments my_code_no_val_gate --out my_final --steps 5 --money 100
```

`--start-from` copies the original prompt's first evaluations (the baseline and step 1's
current tutor), which every mode makes identically; `src.combined --from` copies prompt-only's
step 1, which is also combined's first free step; an ablated run copies only the steps it shares
with the full run (step 1 for no memory and no validation gate, none for no judge comments).
The tutor ablations (`src/tutor_ablations.py`) and figures (`src/figures.py`) read the `r5_*`
runs and `runs/final_r5`; point their constants at other runs to use them there. Rerunning a
command resumes: finished evaluations and Claude replies are reused.

**Seeds and determinism.** The splits are fixed by `SPLIT_SEED = 0` and saved in
`data/splits/`. Every tutor and student call passes a seed: 0 for the baseline, the
optimization problems and the held-out problems; at step *i*, the candidate and the rerun of
the current tutor on the validation problems both use seed *i*. The judge runs at temperature
0. Hosted models are not bitwise deterministic even with seeds, so a rerun from scratch gives
somewhat different numbers; the saved runs reproduce every reported number exactly.

**How the saved runs were made.** Code's steps 1–8 and prompt-only's steps 1–6 were first run
with a keep threshold of 0.08 and copied into these runs with `--copy-steps-from` (recorded in
their `setup.json`): under threshold 0 every one of those keep decisions is the same, and a
step depends only on the steps before it. All copied files are included, and `--replay`
remakes every decision from them.

### Human check of the judge (local, no API calls)

```bash
python -m src.human_eval serve    # rate the 40 sampled conversations at http://localhost:8000
python -m src.human_eval report   # human vs judge agreement -> runs/human_eval/report.md
```

The 40 conversations (10 held-out problems × the original prompt and each mode's 5-step pick)
were sampled with `python -m src.human_eval sample`; they are shuffled, and the tutor's name is
hidden from the rater. Each rating is saved as soon as it is submitted. For reference, the page
shows the judge's scores next to the rater's buttons (`serve --blind` hides them).

A cheaper automated check: two deliberately bad tutors in `prompts/sanity/` (one agrees with
every answer, one just gives the answer away) should get low scores, e.g.
`python -m src.evaluate --prompt prompts/sanity/bad_give_answer.txt --split val --limit 5 --show --out runs/sanity/bad_give_answer.jsonl`.

## How it works

- **Data** (`src/data.py`). MathDial (test split) problems with a student's incorrect solution
  and the teacher's description of the misconception; rows missing a field or a numeric answer
  are dropped, one scenario per problem. Splits: 30 optimization problems (`opt`, shown to
  Claude), 60 validation problems (`val60`, used to keep or reject candidates, never shown to
  Claude) and 50 held-out problems (`heldout`, only for the final comparison).
- **Conversation** (`src/conversation.py`). The simulated student opens with its incorrect
  solution; the tutor and student alternate until the student's `Final answer:` is correct or
  after 10 tutor turns. The tutor's system prompt always ends with a fixed block holding the
  problem, the correct answer and the reference solution, which Claude can't change.
- **Judge** (`src/evaluate.py`, `prompts/judge.txt`). Scores each conversation 1–5 on math
  correctness, scaffolding, misconception handling and adaptation; the overall score is their
  mean. Student success (solved or not) is computed from the student's final answer.
- **Loop** (`src/loop.py`). Each step runs the current tutor on the optimization problems,
  shows Claude every transcript with its scores and the judge's comments, and asks for one
  candidate. The candidate is run on the optimization and validation problems; the current
  tutor is rerun on the validation problems with the same seed, and the candidate is kept if
  its validation score is higher (`ACCEPT_THRESHOLD = 0`).
- **Budgets** (`src/budgets.py`). Both budgets are cutoffs on the 8-step runs. The step budget
  is the best tutor within the first N steps; the money budget is the best tutor found before
  the run's spending (every call of every step: tutor, student, judge and Claude; the shared
  baseline excluded) reaches $X.
- **Code tutors are checked before they run** (`src/code_level.py`). A candidate file must
  define `PROMPT` and `reply`, import only `re`, `json` or `math`, avoid file, network and
  `exec`/`eval` access, and run on sample turns with a fake model within a time limit. A file
  that fails gets one retry with the problems shown to Claude; if the retry fails too, the step
  is wasted. These checks catch mistakes; they are not a security sandbox.
- **Combined mode** (`src/combined.py`). A design is checked (3–6 settings, valid names, and
  every setting at "keep" must reproduce the current prompt); an invalid design or settings
  reply makes the step a wasted step. The settings steps reuse constrained mode
  (`src/constrained.py`: one fixed template with five slots), which can also run on its own
  (`--mode constrained`).
- **Baselines.** No tutor (a fixed "please check your solution and try again" message) and the
  original prompt (`prompts/prompt_only/tutor_v0.txt`), both on the same held-out problems.
- **Optimizer ablations** (`--ablation` in `src/loop.py`). The code-mode optimizer with one part
  removed, 5 steps each: no memory (Claude doesn't see its earlier proposals and their scores),
  no judge comments (it sees scores and transcripts only), no validation gate (every candidate
  that passes the code checks is kept). Each run's best tutor within 5 steps is compared on
  held-out with the full optimizer's.
- **Tutor ablations** (`src/tutor_ablations.py`). Held-out runs of code v4 and combined v2 with
  one component of the found tutor removed at a time (what the found tutors rely on).

## Code layout

| Concern | Files |
|---|---|
| Settings | `src/config.py` (every setting, model and path) |
| Data processing | `src/data.py` (MathDial cleaning, splits, answer parsing) |
| Simulation | `src/conversation.py` (tutor and student turns, one conversation) |
| Evaluation | `src/evaluate.py` (the judge, running a tutor on a split, metrics) |
| Improvement agent | `src/improver.py` (Claude's input and call), `src/prompt_only.py`, `src/code_level.py` (with the automated checks), `src/combined.py`, `src/constrained.py` (settings steps) |
| Experiment | `src/loop.py` (the improvement loop), `src/heldout.py` (final held-out comparison), `src/tutor_ablations.py` |
| Analysis | `src/budgets.py`, `src/analysis.py` |
| Visualization | `src/figures.py` (paper figures and tables), `src/demo.py` + `src/viewer_template.html` (replay and viewer), `src/demo_step.py` + `src/demo_step_template.html` (one step of the code run as four slides, `runs/demo_step.html`) |
| Human evaluation | `src/human_eval.py` + `src/human_eval.html` |
| Infrastructure | `src/llm.py` (OpenRouter client, cost ledger, budget stop, call blocking for replays) |
| Prompts | `prompts/`: student, judge, and each mode's starting tutor and agent prompt |
| Results | `runs/r5_*` (the paper's runs), `runs/final_r5` (held-out results and summaries), `runs/human_eval`, `report/figures` |
| Tests | `tests/` (a fake LLM, no API calls) |

There is no model training: the tutor model is fixed and only its prompt or code changes.

## Settings

All settings are in `src/config.py`:

| Setting | Meaning |
|---|---|
| `TUTOR_MODEL`, `STUDENT_MODEL`, `JUDGE_MODEL`, `EVAL_JUDGE_MODEL`, `IMPROVER_MODEL` | models (OpenRouter slugs); both judges are GPT-5-mini at low reasoning |
| `*_TEMPERATURE` | 0.7 for tutor, student and Claude; 0 for the judge |
| `STUDENT_PROMPT`, `JUDGE_PROMPT` | `student_strict.txt`, `judge.txt` |
| `RUN_STEPS` | optimization steps per run (8) |
| `STEP_BUDGET`, `MONEY_BUDGET` | default budgets of the tables (5 steps, $5.00) |
| `ACCEPT_THRESHOLD` | how much a candidate must beat the current tutor by (0) |
| `REUSE_CURRENT_OPT` | reuse the current tutor's optimization results instead of rerunning them |
| `MAX_TUTOR_CALLS` | code mode: tutor-model calls allowed per turn (3) |
| `COMBINED_FREE_STEPS` | combined mode: free steps per settings step (1: E M E M ...) |
| `MAX_TURNS` | tutor turns per conversation (10) |
| `SPLIT_SIZES`, `VAL_SPLIT`, `SPLIT_SEED` | split sizes, the validation split (`val60`), the shuffle seed (0) |
| `MAX_WORKERS` | conversations run in parallel (30) |
| `PROVIDER_PIN` | the tutor model always runs on one provider (DeepInfra, fp8), with no fallback |

To rebuild the splits from MathDial: `python -m src.data --force`, then
`python -m src.data --add-val90` and `--add-val60` (the result matches `data/splits/`).
Spending so far: `python -m src.llm`.
