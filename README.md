# Self-improving AI math tutor (CS 329Z)

An improvement agent (Claude Sonnet 5.5) repeatedly edits a small tutor (Llama 3.1 8B). The
tutor talks with simulated students (Gemini 3.5 Flash-Lite) built from MathDial
misconceptions, and an LLM judge (GPT-5-mini) grades each conversation on four rubric
dimensions. We compare how much the agent may change, under the same budget of optimization
steps and the same budget of money:

- **constrained prompt rewrite**: the agent chooses one value for each of five predefined settings, and each value adds a
  fixed sentence to the prompt template.
- **free prompt rewrite**: the agent rewrites the tutor's whole system prompt.
- **combined** (EM): free prompt rewrites alternate with constrained settings steps.
  In a settings step, Claude turns the rewrite just before it into a few settings of its own
  design, then picks one value per setting.
- **code**: Claude rewrites the tutor's Python file: its prompt and its per-turn workflow, with
  up to 3 tutor-model calls per turn and a `state` dict as memory across turns.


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

`python -m src.demo` reruns the real improvement loop on the saved runs (`runs/prompt_only`,
`runs/combined`, `runs/code`). Every conversation, judge score and Claude reply comes from 
the saved files, and every keep decision is made again: the replay reproduces the paper's runs exactly. 
For each step it prints the current tutor's score, the first line of Claude's diagnosis, 
the change Claude made, the candidate's validation score and whether it was kept. 
It then writes `runs/viewer.html` and opens it: per run, the validation score after each step, 
Claude's full analysis and proposal at each step, and 30 validation problems with any two tutor 
versions side by side. 
`python -m src.figures` rewrites `report/figures/` with the same files that are committed.

### 2. A quick experiment with an API key (about $0.10, a few minutes)

Copy `.env.example` to `.env` and set `OPENROUTER_API_KEY` (an [OpenRouter](https://openrouter.ai)
key). Then run one step of the improvement loop on 3 problems per split:

```bash
python -m src.loop --run-id quick --mode code --steps 1 --limit 3
```

It prints the original tutor's validation score, then the score of Claude's new tutor and
whether it was kept. Claude's analysis is in `runs/quick/improver_iter1.txt` and its new tutor in
`runs/quick/prompts/v1.py`. Use `--mode prompt_only` or `--mode combined` for the other modes.

## Reproducing the paper

### Tables and figures from the saved results

The paper's runs and held-out results are included: `runs/prompt_only`, `runs/combined`,
`runs/code`, the optimizer ablations `runs/code_no_*`, and `runs/final`. These commands
rebuild every table and figure from them without any API call (the outputs are identical to
the committed files):

```bash
python -m src.heldout --runs prompt_only combined code --out final --all-current
python -m src.budgets --runs prompt_only combined code --out final
python -m src.budgets --runs prompt_only combined code --out final \
    --steps 8 --money 9 --name budgets_full
python -m src.analysis --runs prompt_only combined code --out final
python -m src.heldout --runs code_no_past code_no_comments code_no_val_gate \
    --out final --steps 5 --money 100 --summary optimizer_ablations_summary.md
python -m src.tutor_ablations
python -m src.figures
python -m src.loop --run-id code --mode code --replay   # replay one run's decisions
```

| Output | Contents |
|---|---|
| `runs/final/summary.md` | held-out results of every kept tutor, and of each mode's pick at every budget |
| `runs/final/budgets.md`, `budgets_full.md` (+ `.png`) | the picks at 5 steps and $5, and at 8 steps and $9 |
| `runs/final/analysis.md` | keeps, repeated evaluations (noise), costs per agent, code tutors' calls, held-out intervals |
| `runs/final/optimizer_ablations_summary.md` | optimizer ablations on held-out |
| `runs/final/tutor_ablations/tutor_ablations.md` | tutor ablations on held-out |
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
The tutor ablations (`src/tutor_ablations.py`) and figures (`src/figures.py`) read the saved
runs and `runs/final`; point their constants at other runs to use them there. Rerunning a
command resumes: finished evaluations and Claude replies are reused.

### Human check of the judge (local, no API calls)

```bash
python -m src.human_eval report   # human vs judge agreement -> runs/human_eval/report.md
```

The 40 conversations (10 held-out problems × the original prompt and each mode's 5-step pick)
were sampled with `python -m src.human_eval sample`; they are shuffled, and the tutor's name is
hidden from the rater. Each rating is saved as soon as it is submitted.

An automated check: two deliberately bad tutors in `prompts/sanity/` (one agrees with
every answer, one just gives the answer away) should get low scores, e.g.
`python -m src.evaluate --prompt prompts/sanity/bad_give_answer.txt --split val --limit 5 --show --out runs/sanity/bad_give_answer.jsonl`.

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
| Results | `runs/prompt_only`, `runs/combined`, `runs/code`, `runs/code_no_*` (the paper's runs), `runs/final` (held-out results and summaries), `runs/human_eval`, `report/figures` |
| Tests | `tests/` (a fake LLM, no API calls) |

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
