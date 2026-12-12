"""Final comparison, scored by the evaluation judge:
- val: the saved val conversations of each run's starting tutor and best tutors, re-scored;
- held-out: the no-tutor baseline, the original prompt and each run's best tutors, run on
  the 50 held-out scenarios (1 seed).
A run's best tutors are its best within the step budget and within the money budget
(src/budgets.py); they are often the same tutor, which is then run only once. With
--all-current, every tutor that became a run's current tutor is run instead, so the pick of any
step or money budget has held-out results, and the summary adds a table of the held-out results
at every step budget and every whole-dollar money budget.

Usage: python -m src.heldout --runs r5_prompt_only r5_combined r5_code [--steps 5] [--money 5]
       [--all-current] [--summary summary.md] [--out final]
Rerunning reuses finished files; when they all exist no API calls are made (and no API key is
needed), e.g. to rebuild the paper's summary from the shared results:
    python -m src.heldout --runs r5_prompt_only r5_combined r5_code --out final_r5 --all-current
Writes runs/<out>/summary.md (default runs/final/). Use a separate --out for runs with another
student or judge, so no file of the other runs is reused.
"""

import argparse
import math
from statistics import fmean

from src import budgets, code_level, config, llm
from src.data import read_jsonl
from src.evaluate import evaluate, metrics, rescore
from src.loop import run_setup

COLS = ["overall", *config.RUBRIC_DIMS, "success_rate", "mean_turns"]


def fmt(m: dict, col: str) -> str:
    """A metrics value as the summary table shows it."""
    return f"{m[col]:.0%}" if col == "success_rate" else f"{m[col]:.2f}"


def bests(run_dir, steps: int, money: float) -> list:
    """[(label, history entry)]: the run's best tutor within each budget."""
    history = budgets.load_history(run_dir)
    return [(f"best within {steps} steps", budgets.pick(history, steps=steps)[0]),
            (f"best within ${money:.2f}", budgets.pick(history, money=money)[0])]


def kept(run_dir) -> list:
    """[(label, history entry)]: every tutor that became the run's current tutor after v0."""
    return [(f"kept at step {h['iter']}", h) for h in budgets.load_history(run_dir)[1:]
            if h["accepted"]]


def heldout_path(out, run_dir, version: str):
    """A run's tutor's held-out file; v0 is the original prompt (every mode's v0 sends the tutor
    model the same messages)."""
    name = "original_prompt" if version == "v0" else f"{run_dir.name}_{version}"
    return out / f"heldout_{name}.jsonl"


def by_budget_table(run_dirs: list, out) -> str:
    """Each run's pick at every step budget and every whole-dollar money budget: its version,
    held-out overall, and that minus the original prompt's, paired by problem."""
    base = {r["scenario_id"]: r["overall"] for r in read_jsonl(out / "heldout_original_prompt.jsonl")
            if r["scores"]}
    histories = {d.name: budgets.load_history(d) for d in run_dirs}

    def cell(run_dir, h):
        """One table cell: the version, its held-out overall and its paired gain."""
        records = [r for r in read_jsonl(heldout_path(out, run_dir, h["version"])) if r["scores"]]
        diff = fmean(r["overall"] - base[r["scenario_id"]] for r in records if r["scenario_id"] in base)
        return f"{h['version']}: {fmean(r['overall'] for r in records):.2f} ({diff:+.2f})"

    rows = [(f"{s} step{'s' * (s > 1)}", {"steps": s})
            for s in range(1, max(len(h) for h in histories.values()))]
    top = math.ceil(max(budgets.curve(h)[-1][1] for h in histories.values()))
    rows += [(f"${m}", {"money": m}) for m in range(1, top + 1)]
    text = ("\n## Held-out results by budget\n\nEach run's best tutor within the budget: held-out "
            "overall (minus the original prompt's, paired by problem).\n\n| budget | "
            + " | ".join(d.name for d in run_dirs) + " |\n|" + "---|" * (len(run_dirs) + 1) + "\n")
    for label, budget in rows:
        text += f"| {label} | " + " | ".join(
            cell(d, budgets.pick(histories[d.name], **budget)[0]) for d in run_dirs) + " |\n"
    return text


def same_judge_as_eval(setup: dict) -> bool:
    """Whether a run's loop judge is the evaluation judge (same model, prompt and reasoning
    effort), so its val conversations need no rescoring."""
    return (setup.get("models", {}).get("judge") == config.EVAL_JUDGE_MODEL
            and setup.get("judge_prompt", "judge.txt") == config.JUDGE_PROMPT
            and setup.get("reasoning_effort", {}).get(config.EVAL_JUDGE_MODEL)
            == config.REASONING_EFFORT.get(config.EVAL_JUDGE_MODEL))


def load_tutor(run_dir, version):
    """A saved tutor as evaluate() runs it: prompt text, or a code tutor."""
    code = run_dir / "prompts" / f"{version}.py"
    if code.exists():
        return code_level.CodeTutor(code.read_text())
    return (run_dir / "prompts" / f"{version}.txt").read_text()


def main():
    """Run (or reuse) the held-out evaluations and write the summary."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", nargs="+", required=True, help="run ids to compare")
    parser.add_argument("--steps", type=int, default=config.STEP_BUDGET)
    parser.add_argument("--money", type=float, default=config.MONEY_BUDGET)
    parser.add_argument("--all-current", action="store_true",
                        help="run every tutor that became a run's current tutor, not only the "
                             "picks of --steps and --money, and add the held-out results by budget")
    parser.add_argument("--summary", default="summary.md", help="output file name in the output folder")
    parser.add_argument("--out", default="final", help="output folder in runs/")
    args = parser.parse_args()
    out = config.RUNS_DIR / args.out
    run_dirs = [config.RUNS_DIR / run_id for run_id in args.runs]
    missing = [d for d in run_dirs if not (d / "history.json").exists()]
    if missing:
        parser.error("no finished run in " + ", ".join(str(d) for d in missing))
    picks = {d.name: kept(d) if args.all_current else bests(d, args.steps, args.money)
             for d in run_dirs}
    # val conversations the loop already scored with the evaluation judge aren't rescored
    same_judge = {d.name: same_judge_as_eval(run_setup(d)) for d in run_dirs}

    # (label, prompt text, output file name)
    tutors = [("no tutor", None, "no_tutor"),
              ("original prompt", config.fill_prompt("prompt_only/tutor_v0.txt"), "original_prompt")]
    for run_dir in run_dirs:
        for label, h in picks[run_dir.name]:
            tutors.append((f"{run_dir.name} {label} ({h['version']})",
                           load_tutor(run_dir, h["version"]), f"{run_dir.name}_{h['version']}"))
    llm.prepare_calls(
        [out / f"heldout_{file}.jsonl" for _, _, file in tutors]
        + [out / f"val_{d.name}_{h['version']}.jsonl" for d in run_dirs if not same_judge[d.name]
           for _, h in [("start", {"version": "v0"}), *picks[d.name]]
           if h["version"] == "v0" or h.get("val") is not None])

    val_rows = []
    for run_dir in run_dirs:
        setup = run_setup(run_dir)
        for label, h in [("start", {"iter": 0, "version": "v0"}), *picks[run_dir.name]]:
            if h.get("val") is None and h["iter"] > 0:  # kept without validation (no_val_gate)
                continue
            records = read_jsonl(run_dir / f"iter{h['iter']}_val.jsonl")
            if not same_judge[run_dir.name]:
                records = rescore(records, setup["val_split"],
                                  out / f"val_{run_dir.name}_{h['version']}.jsonl",
                                  config.EVAL_JUDGE_MODEL)
            val_rows.append((f"{run_dir.name} {label} ({h['version']})", records))

    heldout_rows = [(name, evaluate(prompt_text, "heldout", out / f"heldout_{file}.jsonl",
                                    version=name, judge_model=config.EVAL_JUDGE_MODEL))
                    for name, prompt_text, file in tutors]

    text = f"# Final comparison (evaluation judge: {config.EVAL_JUDGE_MODEL})\n"
    for title, rows in [("Validation conversations, re-scored", val_rows),
                        ("Held-out scenarios (50, 1 run each)", heldout_rows)]:
        text += f"\n## {title}\n\n| tutor | " + " | ".join(COLS) + " |\n|" + "---|" * (len(COLS) + 1) + "\n"
        for name, records in rows:
            m = metrics(records)
            text += f"| {name} | " + " | ".join(fmt(m, c) for c in COLS) + " |\n"
    if args.all_current:
        text += by_budget_table(run_dirs, out)
    out.mkdir(parents=True, exist_ok=True)
    (out / args.summary).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
