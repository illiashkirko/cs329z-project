"""MathDial scenarios, the opt / val / heldout splits, and answer parsing.

Usage: python -m src.data [--force]   (rebuilds data/splits/)
"""

import argparse
import json
import random
import re
from pathlib import Path

from src import config

_NUM = r"-?\d[\d,]*(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?"
_NUM_RE = re.compile(_NUM)
_FINAL_RE = re.compile(r"final\s+answer\s*(?:is)?\s*[:=]?[\s*_]*\$?\s*(" + _NUM + ")", re.IGNORECASE)


def parse_number(text: str, final_answer: bool = False):
    """Last number in text, or None. With final_answer=True, only a number written as
    'Final answer: <number>' counts. Handles $, commas, decimals and fractions a/b."""
    found = (_FINAL_RE if final_answer else _NUM_RE).findall(text or "")
    if not found:
        return None
    num, _, den = found[-1].replace(",", "").replace(" ", "").partition("/")
    try:
        return float(num) / float(den) if den else float(num)
    except (ValueError, ZeroDivisionError):
        return None


def fmt_number(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"



def build_scenario(row: dict):
    """One scenario from a MathDial row, or None if the row is unusable.
    The original teacher dialogue (row["conversation"]) is deliberately never used."""
    fields = ["question", "ground_truth", "student_incorrect_solution", "student_profile",
              "teacher_described_confusion"]
    if any(not (row.get(f) or "").strip() for f in fields):
        return None
    # MathDial solutions end with a bare-number line holding the final answer.
    solution = row["ground_truth"].strip().splitlines()
    attempt = row["student_incorrect_solution"].strip().splitlines()
    answer, wrong = parse_number(solution[-1]), parse_number(attempt[-1])
    if len(solution) < 2 or len(attempt) < 2 or answer is None or wrong is None \
            or abs(answer - wrong) < 1e-6:
        return None
    return {
        "id": str(row["qid"]),
        "qid": str(row["qid"]),
        "problem": row["question"].strip(),
        "answer": answer,
        "answer_text": "\n".join(solution[:-1]).strip(),
        "incorrect_solution": "\n".join(attempt[:-1]).strip(),
        "wrong_answer": wrong,
        "misconception": row["teacher_described_confusion"].strip(),
        "profile": row["student_profile"].strip(),
    }


def read_jsonl(path) -> list:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def load_split(name: str) -> list:
    return read_jsonl(config.SPLITS_DIR / f"{name}.jsonl")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="overwrite existing splits")
    args = parser.parse_args()
    if any((config.SPLITS_DIR / f"{s}.jsonl").exists() for s in config.SPLIT_SIZES) and not args.force:
        raise SystemExit("Splits already exist. Use --force to rebuild them.")

    from datasets import load_dataset

    by_qid = {}  # one scenario per problem, so no problem appears in two splits
    for row in load_dataset(config.MATHDIAL_DATASET)[config.MATHDIAL_SPLIT]:
        scn = build_scenario(row)
        if scn and scn["qid"] not in by_qid:
            by_qid[scn["qid"]] = scn
    qids = sorted(by_qid)
    random.Random(config.SPLIT_SEED).shuffle(qids)
    if sum(config.SPLIT_SIZES.values()) > len(qids):
        raise SystemExit(f"Only {len(qids)} usable problems")

    config.SPLITS_DIR.mkdir(parents=True, exist_ok=True)
    start = 0
    for name, size in config.SPLIT_SIZES.items():
        scenarios = [by_qid[q] for q in qids[start:start + size]]
        start += size
        (config.SPLITS_DIR / f"{name}.jsonl").write_text("".join(json.dumps(s) + "\n" for s in scenarios))
        print(f"{name}: {len(scenarios)} scenarios")
    for scn in load_split("opt")[:3]:
        print("\n" + json.dumps(scn, indent=2))


if __name__ == "__main__":
    main()
