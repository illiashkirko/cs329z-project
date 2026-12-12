"""Improvement loop, shared by all modes. The mode module (src/prompt_only.py,
src/constrained.py, src/code_level.py or src/combined.py) decides what a tutor is and how
Claude proposes a new one.

Usage: python -m src.loop --run-id prompt_only --mode prompt_only|constrained|code|combined
       [--steps 8] [--ablation no_comments|no_past|no_val_gate] [--limit N]
Rerunning the same command resumes: finished evaluations and improver calls are reused.
--limit N uses only the first N problems of each split: a cheap check that the whole loop runs
(e.g. --steps 1 --limit 3 costs about $0.10), not an experiment.
--replay reruns a finished run from its saved files with all API calls blocked, e.g.
    python -m src.loop --run-id r5_code --mode code --replay
--ablation removes one part of the optimizer (see ABLATIONS). The paper's optimizer ablations
are 5-step code runs that share what they can with r5_code:
    python -m src.loop --run-id r5_code_no_past --mode code --steps 5 --ablation no_past \
        --copy-steps-from r5_code
    python -m src.loop --run-id r5_code_no_val_gate --mode code --steps 5 \
        --ablation no_val_gate --copy-steps-from r5_code
    python -m src.loop --run-id r5_code_no_comments --mode code --steps 5 \
        --ablation no_comments --start-from r5_code

A new run records its setup (models, validation split, ...) in setup.json, and a run is only
resumed with the same setup. A run folder without setup.json (made by calling run() directly,
as the tests do, or by the first development round) is replayed with ROUND1's settings.
"""

import argparse
import json
import re
import shutil
from pathlib import Path

from src import code_level, combined, config, constrained, llm, prompt_only
from src.evaluate import evaluate, metrics

MODES = {"prompt_only": prompt_only, "constrained": constrained, "code": code_level,
         "combined": combined}
# The settings of a run without setup.json (run()'s defaults): 30 val problems, and the
# current tutor's score taken from the evaluation that got it kept.
ROUND1 = {"val_split": "val", "rerun_current": False}
# Ablations of the optimizer: a part of Claude's input it is not shown, or the keep rule.
ABLATIONS = {"no_comments": "the judge's written comments (Claude still sees all scores)",
             "no_past": "its earlier proposals in this run and their scores (its memory)",
             "no_val_gate": "the validation check: every candidate that passes the automated "
                            "checks is kept, and validation is not run"}
# How many first steps of a run without ablation an ablated run may copy (--copy-steps-from):
# step 1's proposal sees no earlier proposals and doesn't depend on the keep rule, but it does
# see the judge's comments. None = no limit.
COPYABLE_STEPS = {None: None, "no_past": 1, "no_val_gate": 1, "no_comments": 0}


def current_setup(mode: str, ablation: str = None, limit: int = None) -> dict:
    """The setup a new run records in setup.json. `limit` (problems per split) is None for
    real runs; runs made before it existed have no "limit" key, read as None."""
    setup = {"mode": mode, "ablation": ablation, "limit": limit,
             "models": {"tutor": config.TUTOR_MODEL, "student": config.STUDENT_MODEL,
                        "judge": config.JUDGE_MODEL, "improver": config.IMPROVER_MODEL},
             "student_prompt": config.STUDENT_PROMPT,
             "judge_prompt": config.JUDGE_PROMPT, "reasoning_effort": config.REASONING_EFFORT,
             "val_split": config.VAL_SPLIT, "rerun_current": True,
             "accept_threshold": config.ACCEPT_THRESHOLD,
             "reuse_current_opt": config.REUSE_CURRENT_OPT}
    if mode == "combined":
        setup["free_steps"] = config.COMBINED_FREE_STEPS
    return setup


def run_setup(run_dir: Path) -> dict:
    """The setup a run was made with: its setup.json, or ROUND1 for runs made before it."""
    path = run_dir / "setup.json"
    return json.loads(path.read_text()) if path.exists() else dict(ROUND1)


SHARED_START = ["iter0_val.jsonl", "iter1_opt.jsonl", "iter1_val_current.jsonl"]


def copy_start(src: Path, dst: Path) -> None:
    """Start a new run at `dst` with the evaluations of the original prompt that every run
    makes first (SHARED_START: the baseline, and step 1's current tutor on opt and its val
    rerun), copied from the run `src` made with the same setup in another mode. Every mode's
    starting tutor sends the tutor model the same messages, so these are the same evaluations."""
    if (dst / "history.json").exists():
        raise SystemExit(f"{dst} already has steps")
    src_setup = run_setup(src)
    differ = [k for k, v in current_setup(src_setup.get("mode", "")).items()
              if k not in ("mode", "free_steps") and src_setup.get(k) != v]
    if differ:
        raise SystemExit(f"{src} was made with a different setup ({', '.join(differ)})")
    missing = [name for name in SHARED_START if not (src / name).exists()]
    if missing:
        raise SystemExit(f"{src} doesn't have {', '.join(missing)} yet")
    dst.mkdir(parents=True, exist_ok=True)
    for name in SHARED_START:
        shutil.copy2(src / name, dst / name)


STEP_FILE = re.compile(r"(?:iter|^v)(\d+)[._]")  # iter3_val.jsonl, improver_iter3.txt, v3.py


def copy_steps(src: Path, dst: Path, mode: str, ablation: str = None) -> int:
    """Start a new run at `dst` with the steps of the run `src`, made in the same mode with the
    same setup except the keep threshold, up to the first step whose keep decision changes under
    the current ACCEPT_THRESHOLD (or all its steps if none does). The new run replays the copied
    steps from their saved files at no cost, making each decision again, and continues after
    them. This is valid because a step's proposal and evaluations depend only on the steps
    before it, which are the same in both runs. An ablated run copies at most
    COPYABLE_STEPS[ablation] steps of a run without ablation. Returns the number of steps
    copied."""
    if COPYABLE_STEPS[ablation] == 0:
        raise SystemExit(f"with ablation {ablation}, Claude's input differs from step 1 on, so no "
                         "step can be copied; use --start-from to share the baseline")
    if (dst / "history.json").exists():
        raise SystemExit(f"{dst} already has steps")
    if run_setup(src).get("ablation"):
        raise SystemExit(f"{src} is an ablated run; copy steps from a run without ablation")
    src_setup = {"judge_prompt": "judge.txt", **run_setup(src)}  # made before judge_prompt was recorded
    differ = [k for k, v in current_setup(mode).items()
              if k != "accept_threshold" and src_setup.get(k) != v]
    if differ:
        raise SystemExit(f"{src} was made with a different setup ({', '.join(differ)})")
    history = json.loads((src / "history.json").read_text())
    n = len(history) - 1
    for h in history[1:]:
        kept = not h.get("invalid") and h["val"] > h["val_current"] + config.ACCEPT_THRESHOLD
        if kept != h["accepted"]:
            n = h["iter"]
            break
    if COPYABLE_STEPS[ablation] is not None:
        n = min(n, COPYABLE_STEPS[ablation])
    (dst / "prompts").mkdir(parents=True, exist_ok=True)
    for path in [*src.iterdir(), *(src / "prompts").iterdir()]:
        match = STEP_FILE.search(path.name)
        if path.is_file() and match and int(match.group(1)) <= n:
            shutil.copy2(path, dst / path.relative_to(src))
    copied = history[:n + 1]  # keeps Claude's usage of the copied steps
    if ablation:
        copied[0] = {**copied[0], "ablation": ablation}
    (dst / "history.json").write_text(json.dumps(copied, indent=2))
    return n


def run(run_dir: Path, n_steps: int = config.RUN_STEPS, mode: str = "prompt_only",
        ablation: str = None, val_split: str = "val", rerun_current: bool = False,
        reuse_current_opt: bool = False, limit: int = None) -> list:
    """Baseline on val, then n_steps rounds of: current tutor on opt -> Claude proposes a
    candidate -> candidate on opt (its score is shown to Claude in later rounds) and on val ->
    keep it if its val score beats the current one by more than ACCEPT_THRESHOLD.
    With rerun_current, the current tutor is also rerun on val at every step, with the same
    problems and seed as the candidate (seed = step number), and the candidate is compared
    with that fresh score; otherwise with the score from the evaluation that got the current
    tutor kept, which is biased upward by that selection.
    Each history entry records its cost in dollars (all calls: tutor, student, judge, Claude),
    which the money budget uses. A code candidate that fails its checks twice is a wasted
    step: it is not run, and the step costs only the current tutor's opt run and Claude.
    With reuse_current_opt, the current tutor is run on opt only at step 1; later steps reuse
    its opt results from the step that last ran it (the current tutor's, or the kept
    candidate's: the same tutor, problems and seed), named in the entry's "current_opt".
    `ablation` (a key of ABLATIONS) hides one part of Claude's input, or (no_val_gate) keeps
    every valid candidate without running validation; everything else is unchanged. `limit` runs only the first `limit` problems of each split (a quick check).
    Writes history.json and returns it."""
    m = MODES[mode]
    (run_dir / "prompts").mkdir(parents=True, exist_ok=True)
    current, current_version = m.initial(run_dir), "v0"

    history_path = run_dir / "history.json"
    previous = json.loads(history_path.read_text()) if history_path.exists() else []
    if previous and previous[0].get("ablation") != ablation:
        raise SystemExit(f"{run_dir} was run with ablation {previous[0].get('ablation')}, "
                         f"not {ablation}")

    val0 = metrics(evaluate(m.to_prompt(current), val_split, run_dir / "iter0_val.jsonl",
                            version="v0", limit=limit))
    val_current = val0["overall"]
    history = [{"iter": 0, "version": "v0", "val": val_current, "accepted": True,
                "cost": val0["cost"]}]
    if ablation:
        history[0]["ablation"] = ablation
    print(f"iter 0: v0 val = {val_current:.3f}")

    past = []  # every earlier candidate: {"version", "tutor", "accepted", "opt": its opt metrics}
    current_opt = None  # with reuse_current_opt: (records, file) of the current tutor on opt
    for i in range(1, n_steps + 1):
        if reuse_current_opt and current_opt:
            (opt, opt_file), opt_cost = current_opt, 0.0
        else:
            opt_file = f"iter{i}_opt.jsonl"
            opt = evaluate(m.to_prompt(current), "opt", run_dir / opt_file,
                           version=current_version, limit=limit)
            opt_cost = metrics(opt)["cost"]
            current_opt = (opt, opt_file)
        shown = [{k: v for k, v in r.items() if k != "comment"} for r in opt] \
            if ablation == "no_comments" else opt
        candidate, usage = m.propose(current, shown, run_dir, i, [] if ablation == "no_past" else past)
        if not usage and len(previous) > i:  # resumed: keep the usage logged first time
            usage = previous[i].get("improver_tokens")
        step_cost = opt_cost + (usage or {}).get("cost", 0)
        reused = {"current_opt": opt_file} if reuse_current_opt else {}
        if candidate is None:  # failed the automated checks twice
            history.append({"iter": i, "version": f"v{i}", "parent": current_version, "opt": None,
                            "val": None, "val_current": val_current, "accepted": False,
                            "invalid": True, "improver_tokens": usage, "cost": step_cost, **reused})
            history_path.write_text(json.dumps(history, indent=2))
            print(f"iter {i}: v{i} failed the automated checks -> wasted step")
            past.append({"version": f"v{i}", "tutor": None, "accepted": False, "opt": None})
            continue
        # Claude only ever sees optimization-split scores, never validation ones.
        cand_opt_records = evaluate(m.to_prompt(candidate), "opt",
                                    run_dir / f"iter{i}_cand_opt.jsonl", version=f"v{i}",
                                    limit=limit)
        opt_cand = metrics(cand_opt_records)
        if ablation == "no_val_gate":  # keep it without validation (none is run)
            history.append({"iter": i, "version": f"v{i}", "parent": current_version,
                            "opt": opt_cand["overall"], "val": None, "val_current": None,
                            "accepted": True, "improver_tokens": usage,
                            "cost": step_cost + opt_cand["cost"], **reused})
            history_path.write_text(json.dumps(history, indent=2))
            print(f"iter {i}: v{i} kept (no validation gate)")
            past.append({"version": f"v{i}", "tutor": candidate, "accepted": True, "opt": opt_cand})
            current, current_version, val_current = candidate, f"v{i}", None
            current_opt = (cand_opt_records, f"iter{i}_cand_opt.jsonl")
            continue
        seeds = (i,) if rerun_current else (0,)
        if rerun_current:
            rerun = metrics(evaluate(m.to_prompt(current), val_split,
                                     run_dir / f"iter{i}_val_current.jsonl", seeds=seeds,
                                     version=current_version, limit=limit))
            val_current = rerun["overall"]
            step_cost += rerun["cost"]
        val_metrics = metrics(evaluate(m.to_prompt(candidate), val_split,
                                       run_dir / f"iter{i}_val.jsonl", seeds=seeds,
                                       version=f"v{i}", limit=limit))
        val_cand = val_metrics["overall"]
        accepted = val_cand > val_current + config.ACCEPT_THRESHOLD
        history.append({"iter": i, "version": f"v{i}", "parent": current_version,
                        "opt": opt_cand["overall"], "val": val_cand, "val_current": val_current,
                        "accepted": accepted, "improver_tokens": usage,
                        "cost": step_cost + opt_cand["cost"] + val_metrics["cost"], **reused})
        history_path.write_text(json.dumps(history, indent=2))
        print(f"iter {i}: v{i} val = {val_cand:.3f} vs current {val_current:.3f}"
              f"{' (rerun)' if rerun_current else ''} -> {'ACCEPT' if accepted else 'reject'}")
        past.append({"version": f"v{i}", "tutor": candidate, "accepted": accepted, "opt": opt_cand})
        if accepted:
            current, current_version, val_current = candidate, f"v{i}", val_cand
            current_opt = (cand_opt_records, f"iter{i}_cand_opt.jsonl")

    print(f"current tutor: {current_version}"
          + (f" (val {val_current:.3f})" if val_current is not None else ""))
    return history


def main():
    """Start, resume or replay a run (see the module docstring)."""
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--run-id", help="run folder under runs/")
    target.add_argument("--run-dir", type=Path, help="any run folder, e.g. runs/r5_code")
    parser.add_argument("--mode", required=True, choices=list(MODES))
    parser.add_argument("--steps", type=int,
                        help=f"optimization steps (default: the same for every mode, "
                             f"{config.RUN_STEPS}; with --replay, the run's own steps)")
    parser.add_argument("--ablation", choices=list(ABLATIONS),
                        help="remove one part of the optimizer: " + "; ".join(
                            f"{k}: {v}" for k, v in ABLATIONS.items()))
    parser.add_argument("--limit", type=int, metavar="N",
                        help="use only the first N problems of each split (a quick check, not an "
                             "experiment)")
    parser.add_argument("--replay", action="store_true",
                        help="rerun a finished run from its saved files; any API call is an error")
    start = parser.add_mutually_exclusive_group()
    start.add_argument("--start-from", metavar="RUN_ID",
                       help="a new run copies the original prompt's first evaluations (baseline, "
                            "step 1's current tutor) from this run, made with the same setup")
    start.add_argument("--copy-steps-from", metavar="RUN_ID",
                       help="a new run copies this run's steps (same mode and setup except the "
                            "keep threshold) up to the first keep decision that changes, then "
                            "continues")
    args = parser.parse_args()
    if args.steps is not None and args.steps < 1:
        parser.error("--steps must be at least 1")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    run_dir = args.run_dir or config.RUNS_DIR / args.run_id
    if args.replay and not (run_dir / "history.json").exists():
        parser.error(f"{run_dir} has no finished steps to replay")
    setup = run_setup(run_dir)
    steps, ablation = args.steps or config.RUN_STEPS, args.ablation
    if args.replay:  # by default, the run's own steps and ablation
        llm.block_calls()
        recorded = json.loads((run_dir / "history.json").read_text())
        steps = args.steps or len(recorded) - 1
        ablation = args.ablation or recorded[0].get("ablation")
    else:
        config.check_ready()
        new = current_setup(args.mode, args.ablation, args.limit)
        if (run_dir / "setup.json").exists():
            changed = [k for k in new if setup.get(k) != new[k]]
            if changed:
                raise SystemExit(f"{run_dir} was made with a different setup ({', '.join(changed)}); "
                                 "use a new --run-id, or --replay")
        elif (run_dir / "history.json").exists():
            raise SystemExit(f"{run_dir} was made before 2026-12-01 with Gemini 2.5 Flash, which is "
                             "retired, so it can't be continued; it can be replayed with --replay")
        else:
            if args.start_from:
                copy_start(config.RUNS_DIR / args.start_from, run_dir)
                new = dict(new, start_copied_from=args.start_from)
            if args.copy_steps_from:
                n = copy_steps(config.RUNS_DIR / args.copy_steps_from, run_dir, args.mode,
                               args.ablation)
                new = dict(new, steps_copied_from=args.copy_steps_from, steps_copied=n)
                print(f"{run_dir}: copied steps 1-{n} from {args.copy_steps_from}")
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "setup.json").write_text(json.dumps(new, indent=2) + "\n")
            setup = new
    run(run_dir, steps, args.mode, ablation, setup["val_split"], setup["rerun_current"],
        setup.get("reuse_current_opt", False), setup.get("limit"))


if __name__ == "__main__":
    main()
