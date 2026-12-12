"""Run a tutor prompt on a split and grade every conversation with an LLM judge.

Usage: python -m src.evaluate --prompt prompts/prompt_only/tutor_v0.txt --split val \
           --out runs/smoke/v0_val.jsonl [--limit 3] [--show] [--eval-judge]
A --prompt ending in .py is run as a code tutor (src/code_level.py); --prompt none runs the
no-tutor baseline. --show prints each conversation with the judge's scores and comment.
Conversations use seed 0, as on the held-out set.
"""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import fmean

from tqdm import tqdm

from src import config, llm
from src.conversation import format_transcript, run_conversation
from src.data import fmt_number, load_split, read_jsonl


def judge(scn: dict, record: dict, model: str = config.JUDGE_MODEL) -> dict:
    """Grade one conversation record in place and return it. `model` is the optimization judge
    by default, or config.EVAL_JUDGE_MODEL. Adds "scores" (dimension -> 1-5, or None if the
    reply can't be parsed after one retry), "overall", "comment" and tokens["judge"]."""
    if record["success"]:
        outcome = f"The student reached the correct answer after {record['n_turns']} tutor turns."
    else:
        outcome = f"The student did not reach the correct answer within {config.MAX_TURNS} tutor turns."
    prompt = config.fill_prompt(
        config.JUDGE_PROMPT, problem=scn["problem"], answer=fmt_number(scn["answer"]),
        misconception=scn["misconception"], outcome=outcome,
        transcript=format_transcript(record["messages"]))
    messages = [{"role": "user", "content": prompt}]
    usage = record["tokens"].setdefault("judge", {})

    for _ in range(2):
        text = llm.chat(model, messages, config.JUDGE_TEMPERATURE, usage=usage, json_mode=True)
        try:
            data = json.loads(re.search(r"\{.*\}", text, re.DOTALL).group(0))
            scores = {dim: data[dim] for dim in config.RUBRIC_DIMS}
            valid = (all(isinstance(v, (int, float)) and 1 <= v <= 5 for v in scores.values())
                     and isinstance(data.get("comment"), str))
        except (AttributeError, KeyError, TypeError, json.JSONDecodeError):
            valid = False
        if valid:
            record.update(scores=scores, overall=sum(scores.values()) / len(scores),
                          comment=data["comment"].strip())
            return record
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": "That was not valid. Reply with only the JSON object."}]

    record.update(scores=None, overall=None, comment=f"JUDGE PARSE FAILURE: {text[:300]}")
    return record


def evaluate(prompt_text, split: str, out_path, seeds=(0,), version: str = "",
             limit=None, judge_model: str = config.JUDGE_MODEL) -> list:
    """Run and judge every scenario in `split` and write the records to `out_path`.
    prompt_text=None runs the no-tutor baseline. If `out_path` already exists, it's loaded
    instead (this is how runs resume)."""
    out_path = Path(out_path)
    if out_path.exists():
        print(f"[skip] {out_path} exists, reusing it")
        return read_jsonl(out_path)

    scenarios = {s["id"]: s for s in load_split(split)[:limit]}
    jobs = [(scn, seed) for scn in scenarios.values() for seed in seeds]
    with ThreadPoolExecutor(config.MAX_WORKERS) as pool:
        records = list(tqdm(pool.map(lambda job: run_conversation(prompt_text, *job), jobs),
                            total=len(jobs), desc=f"{out_path.name} conversations"))
    for r in records:
        r["prompt_version"] = version
    return rescore(records, split, out_path, judge_model)


def rescore(records: list, split: str, out_path, judge_model: str = config.JUDGE_MODEL) -> list:
    """Judge saved conversation records (again) with `judge_model` and write them to
    `out_path`. Used directly to score saved val conversations with the evaluation judge."""
    out_path = Path(out_path)
    if out_path.exists():
        print(f"[skip] {out_path} exists, reusing it")
        return read_jsonl(out_path)
    scenarios = {s["id"]: s for s in load_split(split)}
    records = [{**r, "tokens": {k: v for k, v in r["tokens"].items() if k != "judge"}}
               for r in records]
    with ThreadPoolExecutor(config.MAX_WORKERS) as pool:
        records = list(tqdm(pool.map(lambda r: judge(scenarios[r["scenario_id"]], r, judge_model),
                                     records), total=len(records), desc=f"{out_path.name} judge"))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r) + "\n" for r in records))
    tmp.rename(out_path)  # atomic: a crash never leaves a half-written file
    failures = sum(r["scores"] is None for r in records)
    if failures:
        print(f"[warn] {failures} transcript(s) excluded from scores: judge output unparseable")
    return records


def metrics(records: list) -> dict:
    """Means over the records, plus token and cost totals. Judge failures are left out
    of the score means."""
    scored = [r for r in records if r["scores"]]
    if not scored:
        raise RuntimeError("the judge failed on every transcript")
    usages = [u for r in records for u in r["tokens"].values()]
    return {
        "overall": fmean(r["overall"] for r in scored),
        **{d: fmean(r["scores"][d] for r in scored) for d in config.RUBRIC_DIMS},
        "success_rate": fmean(r["success"] for r in records),
        "mean_turns": fmean(r["n_turns"] for r in records),
        "tokens": sum(u.get("prompt_tokens", 0) + u.get("completion_tokens", 0) for u in usages),
        "cost": sum(u.get("cost", 0) for u in usages),
    }


def show(records: list) -> None:
    """Print each conversation, its outcome and the judge's scores and comment."""
    for r in records:
        print(f"\n=== scenario {r['scenario_id']}: "
              f"{'solved' if r['success'] else 'not solved'} after {r['n_turns']} tutor turns ===")
        print(format_transcript(r["messages"]))
        if r["scores"]:
            print("\nJudge: " + ", ".join(f"{d} {r['scores'][d]}" for d in config.RUBRIC_DIMS)
                  + f" (overall {r['overall']:.2f})\n" + r["comment"])
        else:
            print(f"\nJudge: {r['comment']}")


def load_tutor(path: str):
    """The tutor at `path` as evaluate() runs it: prompt text, a checked code tutor (.py), or
    None for "none" (the no-tutor baseline). Exits with a clear message if it can't be used."""
    if path == "none":
        return None
    file = Path(path)
    if not file.is_file():
        raise SystemExit(f"--prompt {path}: no such file")
    if file.suffix != ".py":
        return file.read_text()
    from src.code_level import CodeTutor, check  # here to avoid a circular import
    errors = check(file.read_text())
    if errors:
        raise SystemExit(f"--prompt {path} is not a valid code tutor:\n  - " + "\n  - ".join(errors))
    return CodeTutor(file.read_text())


def main():
    """Run and judge one tutor on a split, and print its metrics."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", required=True,
                        help="tutor prompt file (.txt), code tutor (.py), or none (no tutor)")
    parser.add_argument("--split", default="val", choices=["opt", "val", config.VAL_SPLIT, "heldout"])
    parser.add_argument("--out", required=True, help="output .jsonl path")
    parser.add_argument("--limit", type=int, default=None, help="only the first N scenarios")
    parser.add_argument("--eval-judge", action="store_true", help="score with the evaluation judge")
    parser.add_argument("--show", action="store_true",
                        help="print each conversation with the judge's scores and comment")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")

    tutor = load_tutor(args.prompt)
    config.check_ready()
    records = evaluate(tutor, args.split, args.out,
                       version=Path(args.prompt).stem, limit=args.limit,
                       judge_model=config.EVAL_JUDGE_MODEL if args.eval_judge else config.JUDGE_MODEL)
    if args.show:
        show(records)
    m = metrics(records)
    print(f"n={len(records)}  overall {m['overall']:.2f}  "
          + "  ".join(f"{d} {m[d]:.2f}" for d in config.RUBRIC_DIMS)
          + f"  success {m['success_rate']:.0%}  turns {m['mean_turns']:.1f}  cost ${m['cost']:.3f}")


if __name__ == "__main__":
    main()
