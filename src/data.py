"""MathDial scenarios, the opt / val / heldout splits, and answer parsing.

Data cleaning (build_scenario): a MathDial row becomes a scenario only if it has a problem, a
reference solution ending in a numeric answer, a student's incorrect solution ending in a
different numeric answer, a student profile and the teacher's description of the confusion.
One scenario per problem (qid); the problems are shuffled with config.SPLIT_SEED and cut into
the splits in order, so no problem is in two splits.

Usage: python -m src.data [--force]   (rebuilds data/splits/)
       python -m src.data --add-val90 (adds the 90-problem validation split, nothing else)
       python -m src.data --add-val60 (adds val60: the first 60 problems of val90)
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
    """A number as a person writes it: 12 rather than 12.0, 2.5 as is."""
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
    """The records of a .jsonl file (one JSON object per line)."""
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def load_split(name: str) -> list:
    """The scenarios of data/splits/<name>.jsonl."""
    path = config.SPLITS_DIR / f"{name}.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing; build the splits with: python -m src.data")
    return read_jsonl(path)


def write_split(name: str, scenarios: list):
    """Write a split to data/splits/<name>.jsonl."""
    (config.SPLITS_DIR / f"{name}.jsonl").write_text("".join(json.dumps(s) + "\n" for s in scenarios))
    print(f"{name}: {len(scenarios)} scenarios")


def shuffled_problems() -> tuple:
    """(qids in the fixed shuffled order, qid -> scenario): one scenario per problem, so no
    problem appears in two splits."""
    from datasets import load_dataset

    by_qid = {}
    for row in load_dataset(config.MATHDIAL_DATASET)[config.MATHDIAL_SPLIT]:
        scn = build_scenario(row)
        if scn and scn["qid"] not in by_qid:
            by_qid[scn["qid"]] = scn
    qids = sorted(by_qid)
    random.Random(config.SPLIT_SEED).shuffle(qids)
    return qids, by_qid


def add_val90():
    """Write val90: the val problems plus the next EXTRA_VAL problems in the same
    shuffled order (after opt, val and heldout), leaving every existing split unchanged."""
    qids, by_qid = shuffled_problems()
    start = 0
    for name, size in config.SPLIT_SIZES.items():
        if [s["id"] for s in load_split(name)] != qids[start:start + size]:
            raise SystemExit(f"data/splits/{name}.jsonl doesn't match the shuffled order, so new "
                             "problems might overlap it")
        start += size
    if start + config.EXTRA_VAL > len(qids):
        raise SystemExit(f"Only {len(qids)} usable problems")
    write_split("val90", load_split("val") + [by_qid[q] for q in qids[start:start + config.EXTRA_VAL]])


def add_val60():
    """Write val60: the first 60 problems of val90, i.e. the val problems plus the next 30."""
    val90, val = load_split("val90"), load_split("val")
    if [s["id"] for s in val90[:len(val)]] != [s["id"] for s in val]:
        raise SystemExit("data/splits/val90.jsonl doesn't start with the val problems")
    write_split("val60", val90[:60])


def main():
    """Build the splits (or add val90 / val60) from MathDial."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="overwrite existing splits")
    parser.add_argument("--add-val90", action="store_true",
                        help=f"only write val90.jsonl (val plus {config.EXTRA_VAL} new problems)")
    parser.add_argument("--add-val60", action="store_true",
                        help="only write val60.jsonl (the first 60 problems of val90)")
    args = parser.parse_args()
    if args.add_val90:
        return add_val90()
    if args.add_val60:
        return add_val60()
    if any((config.SPLITS_DIR / f"{s}.jsonl").exists() for s in config.SPLIT_SIZES) and not args.force:
        raise SystemExit("Splits already exist. Use --force to rebuild them.")

    qids, by_qid = shuffled_problems()
    if sum(config.SPLIT_SIZES.values()) > len(qids):
        raise SystemExit(f"Only {len(qids)} usable problems")

    config.SPLITS_DIR.mkdir(parents=True, exist_ok=True)
    start = 0
    for name, size in config.SPLIT_SIZES.items():
        write_split(name, [by_qid[q] for q in qids[start:start + size]])
        start += size
    for scn in load_split("opt")[:3]:
        print("\n" + json.dumps(scn, indent=2))


if __name__ == "__main__":
    main()
