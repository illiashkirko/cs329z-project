"""All settings. Edit values here, not in the modules."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = ROOT / "prompts"
SPLITS_DIR = ROOT / "data" / "splits"
RUNS_DIR = ROOT / "runs"
LEDGER_PATH = RUNS_DIR / "ledger.jsonl"  # every API call with its cost (see src/llm.py)

load_dotenv(ROOT / ".env")
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
# Cloudflare rejects our requests (seed=0, message format) when OpenRouter falls back to it.
PROVIDER_IGNORE = ["Cloudflare"]
# Models served by exactly one provider, with no fallback: the tutor always runs on the same
# weights and quantization (DeepInfra, fp8).
PROVIDER_PIN = {"meta-llama/llama-3.1-8b-instruct": "DeepInfra"}
# Reasoning ("thinking") effort sent for a model; models not listed use their provider's
# default. The judge uses low reasoning: less than half the cost, and a correlation of 0.87 with
# its default reasoning on 270 saved conversations.
REASONING_EFFORT = {"openai/gpt-5-mini": "low"}

# Models (OpenRouter slugs)
TUTOR_MODEL = "meta-llama/llama-3.1-8b-instruct"
# The simulated student. Its prompt keeps it from finding its own error without help (with a
# milder prompt, the student fixed its own error in 98% of problems with no tutor at all).
# Each run's setup.json records the models and prompts it was made with.
STUDENT_PROMPT = "student_strict.txt"
STUDENT_MODEL = "google/gemini-3.5-flash-lite"
JUDGE_MODEL = "openai/gpt-5-mini"         # optimization judge, used inside the loop
JUDGE_PROMPT = "judge.txt"                # the judge prompt (both judges)
EVAL_JUDGE_MODEL = "openai/gpt-5-mini"    # evaluation judge, held-out scoring (the same here)
IMPROVER_MODEL = "anthropic/claude-sonnet-5.5"

TUTOR_TEMPERATURE = 0.7
STUDENT_TEMPERATURE = 0.7
JUDGE_TEMPERATURE = 0.0
IMPROVER_TEMPERATURE = 0.7

# Conversations
MAX_TURNS = 10  # 1 turn = 1 tutor message + 1 student reply
NO_TUTOR_MESSAGE = "Please check your solution and try again."  # the no-tutor baseline
MAX_WORKERS = 30  # conversations run in parallel
MAX_TUTOR_CALLS = 3  # code-level mode: tutor-model calls allowed per turn
# Combined mode (src/combined.py): free prompt rewrites (E-steps) alternate with settings steps
# (M-steps) that choose among settings Claude builds from the rewrite just before: with 1 free
# step per settings step, E M E M ...
COMBINED_FREE_STEPS = 1

# Improvement loop
RUN_STEPS = 8  # optimization steps every run makes, the same for every mode
# Both budgets are read off those runs (src/budgets.py):
STEP_BUDGET = 5  # the best tutor within the first 5 steps
# The best tutor found before a run's spending, after its baseline, reaches this.
MONEY_BUDGET = 5.00
# A candidate is kept only if its val score beats the current tutor's by more than this. 0: any
# higher val score is kept, and the held-out test separates real gains from noise.
ACCEPT_THRESHOLD = 0.0
# Each step's current tutor isn't rerun on the opt problems; its results from the step that last
# ran it (as the current tutor or as the kept candidate: the same tutor, problems and seed) are
# reused. Recorded in setup.json as reuse_current_opt.
REUSE_CURRENT_OPT = True

# Data
MATHDIAL_DATASET = "eth-nlped/mathdial"
MATHDIAL_SPLIT = "test"
SPLIT_SIZES = {"opt": 30, "val": 30, "heldout": 50}
SPLIT_SEED = 0
# Validation split of new runs: val60, the 30 "val" problems plus the next 30 in the same
# shuffled order (python -m src.data --add-val90, then --add-val60; val90 adds the next 60).
VAL_SPLIT = "val60"
EXTRA_VAL = 60

RUBRIC_DIMS = ["math_correctness", "scaffolding", "misconception", "adaptation"]  # overall = mean
TODO_MARKER = "[TODO"  # a prompt file containing this is treated as unfinished


def fill_prompt(name: str, **fields) -> str:
    """Load prompts/<name> and fill its {field} placeholders. Other braces (e.g. JSON
    examples) are left alone."""
    text = (PROMPTS_DIR / name).read_text()
    for key, value in fields.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def check_ready() -> None:
    """Fail fast if the API key, a model slug, a prompt or the data splits are missing."""
    problems = []
    if not os.environ.get("OPENROUTER_API_KEY"):
        problems.append(".env: OPENROUTER_API_KEY is empty")
    for name in ["TUTOR_MODEL", "STUDENT_MODEL", "JUDGE_MODEL", "IMPROVER_MODEL", "EVAL_JUDGE_MODEL"]:
        if not globals()[name]:
            problems.append(f"src/config.py: {name} is empty")
    for path in sorted(PROMPTS_DIR.rglob("*.txt")):
        if TODO_MARKER in path.read_text():
            problems.append(f"{path.relative_to(ROOT)}: contains {TODO_MARKER} placeholders")
    for split in SPLIT_SIZES:
        if not (SPLITS_DIR / f"{split}.jsonl").exists():
            problems.append(f"data/splits/{split}.jsonl missing (run: python -m src.data)")
    if not (SPLITS_DIR / f"{VAL_SPLIT}.jsonl").exists():
        problems.append(f"data/splits/{VAL_SPLIT}.jsonl missing (run: python -m src.data "
                        f"--add-{VAL_SPLIT})")
    if problems:
        raise SystemExit("Not ready to run:\n  - " + "\n  - ".join(problems))
