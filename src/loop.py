"""Improvement loop, shared by both modes. The mode module (src/prompt_only.py or
src/constrained.py) decides what a tutor is and how Claude proposes a new one.

Usage: python -m src.loop --run-id prompt_only --mode prompt_only|constrained [--steps 3]
Rerunning the same command resumes: finished evaluations and improver calls are reused.
--replay reruns a finished run from its saved files with all API calls blocked, e.g.
    python -m src.loop --run-dir examples/constrained --mode constrained --replay
"""

import argparse
import json
from pathlib import Path

from src import config, constrained, llm, prompt_only
from src.evaluate import evaluate, metrics

MODES = {"prompt_only": prompt_only, "constrained": constrained}


def run(run_dir: Path, n_steps: int = config.STEP_BUDGET, mode: str = "prompt_only") -> list:
    """Baseline on val, then n_steps rounds of: current tutor on opt -> Claude proposes a
    candidate -> candidate on opt (its score is shown to Claude in later rounds) and on val ->
    keep it if its val score beats the current one by more than ACCEPT_THRESHOLD.
    Writes history.json and returns it."""
    m = MODES[mode]
    (run_dir / "prompts").mkdir(parents=True, exist_ok=True)
    current, current_version = m.initial(run_dir), "v0"

    history_path = run_dir / "history.json"
    previous = json.loads(history_path.read_text()) if history_path.exists() else []

    val_current = metrics(evaluate(m.to_prompt(current), "val", run_dir / "iter0_val.jsonl",
                                   version="v0"))["overall"]
    history = [{"iter": 0, "version": "v0", "val": val_current, "accepted": True}]
    print(f"iter 0: v0 val = {val_current:.3f}")

    past = []  # every earlier candidate: {"version", "tutor", "accepted", "opt": its opt metrics}
    for i in range(1, n_steps + 1):
        opt = evaluate(m.to_prompt(current), "opt", run_dir / f"iter{i}_opt.jsonl",
                       version=current_version)
        candidate, usage = m.propose(current, opt, run_dir, i, past)
        if not usage and len(previous) > i:  # resumed: keep the usage logged first time
            usage = previous[i].get("improver_tokens")
        # Claude only ever sees optimization-split scores, never validation ones.
        opt_cand = metrics(evaluate(m.to_prompt(candidate), "opt",
                                    run_dir / f"iter{i}_cand_opt.jsonl", version=f"v{i}"))
        val_cand = metrics(evaluate(m.to_prompt(candidate), "val", run_dir / f"iter{i}_val.jsonl",
                                    version=f"v{i}"))["overall"]
        accepted = val_cand > val_current + config.ACCEPT_THRESHOLD
        history.append({"iter": i, "version": f"v{i}", "parent": current_version,
                        "opt": opt_cand["overall"], "val": val_cand, "val_current": val_current,
                        "accepted": accepted, "improver_tokens": usage})
        history_path.write_text(json.dumps(history, indent=2))
        print(f"iter {i}: v{i} val = {val_cand:.3f} vs current {val_current:.3f} -> "
              f"{'ACCEPT' if accepted else 'reject'}")
        past.append({"version": f"v{i}", "tutor": candidate, "accepted": accepted, "opt": opt_cand})
        if accepted:
            current, current_version, val_current = candidate, f"v{i}", val_cand

    print(f"best: {current_version} (val {val_current:.3f})")
    return history


def main():
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--run-id", help="run folder under runs/")
    target.add_argument("--run-dir", type=Path, help="any run folder, e.g. examples/constrained")
    parser.add_argument("--mode", required=True, choices=list(MODES))
    parser.add_argument("--steps", type=int, default=config.STEP_BUDGET,
                        help=f"optimization steps (default: the shared budget, {config.STEP_BUDGET})")
    parser.add_argument("--replay", action="store_true",
                        help="rerun a finished run from its saved files; any API call is an error")
    args = parser.parse_args()
    if args.replay:
        llm.block_calls()
    else:
        config.check_ready()
    run(args.run_dir or config.RUNS_DIR / args.run_id, args.steps, args.mode)


if __name__ == "__main__":
    main()
