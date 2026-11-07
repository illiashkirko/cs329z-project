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

# Models (OpenRouter slugs)
TUTOR_MODEL = "meta-llama/llama-3.1-8b-instruct"
STUDENT_MODEL = "google/gemini-2.5-flash"
JUDGE_MODEL = "google/gemini-2.5-flash"        # optimization judge, used inside the loop
EVAL_JUDGE_MODEL = "openai/gpt-5-mini"         # evaluation judge, held-out scoring only
IMPROVER_MODEL = "anthropic/claude-sonnet-5.5"

TUTOR_TEMPERATURE = 0.7
STUDENT_TEMPERATURE = 0.7
JUDGE_TEMPERATURE = 0.0
IMPROVER_TEMPERATURE = 0.7

# Conversations
MAX_TURNS = 10  # 1 turn = 1 tutor message + 1 student reply
NO_TUTOR_MESSAGE = "Please check your solution and try again."  # the no-tutor baseline
MAX_WORKERS = 8  # conversations run in parallel

# Improvement loop
STEP_BUDGET = 3  # optimization steps per run, the same for every mode
# A candidate is kept only if its val score beats the current tutor's by more than this:
# the largest gap between 3 val runs of the original prompt.
ACCEPT_THRESHOLD = 0.07
MAX_SETTING_CHANGES = 2  # constrained mode: settings a candidate may change (at least 1)

# Data
MATHDIAL_DATASET = "eth-nlped/mathdial"
MATHDIAL_SPLIT = "test"
SPLIT_SIZES = {"opt": 30, "val": 30, "heldout": 50}
SPLIT_SEED = 0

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
    if problems:
        raise SystemExit("Not ready to run:\n  - " + "\n  - ".join(problems))
