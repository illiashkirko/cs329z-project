"""Final comparison, scored by the evaluation judge:
- val: the saved val conversations of each run's starting tutor and best tutor, re-scored;
- held-out: the no-tutor baseline, the original prompt and each run's best tutor, run on
  the 50 held-out scenarios (1 seed).

Usage: python -m src.heldout --runs prompt_only constrained
Rerunning reuses finished files. Writes runs/final/summary.md.
"""

import argparse
import json

from src import config
from src.data import read_jsonl
from src.evaluate import evaluate, metrics, rescore


def best(run_dir) -> dict:
    """The run's last accepted history entry (v0 if nothing was accepted)."""
    return [h for h in json.loads((run_dir / "history.json").read_text()) if h["accepted"]][-1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", nargs="+", required=True, help="run ids to compare")
    args = parser.parse_args()
    config.check_ready()
    out = config.RUNS_DIR / "final"
    run_dirs = [config.RUNS_DIR / run_id for run_id in args.runs]

    val_rows = []
    for run_dir in run_dirs:
        for label, h in [("start", {"iter": 0, "version": "v0"}), ("best", best(run_dir))]:
            records = read_jsonl(run_dir / f"iter{h['iter']}_val.jsonl")
            val_rows.append((f"{run_dir.name} {label} ({h['version']})", rescore(
                records, "val", out / f"val_{run_dir.name}_{h['version']}.jsonl",
                config.EVAL_JUDGE_MODEL)))

    # (label, prompt text, output file name)
    tutors = [("no tutor", None, "no_tutor"),
              ("original prompt", config.fill_prompt("prompt_only/tutor_v0.txt"), "original_prompt")]
    for run_dir in run_dirs:
        version = best(run_dir)["version"]
        tutors.append((f"{run_dir.name} best ({version})",
                       (run_dir / "prompts" / f"{version}.txt").read_text(),
                       f"{run_dir.name}_{version}"))
    heldout_rows = [(name, evaluate(prompt_text, "heldout", out / f"heldout_{file}.jsonl",
                                    version=name, judge_model=config.EVAL_JUDGE_MODEL))
                    for name, prompt_text, file in tutors]

    cols = ["overall", *config.RUBRIC_DIMS, "success_rate", "mean_turns"]
    text = f"# Final comparison (evaluation judge: {config.EVAL_JUDGE_MODEL})\n"
    for title, rows in [("Validation conversations, re-scored", val_rows),
                        ("Held-out scenarios (50, 1 run each)", heldout_rows)]:
        text += f"\n## {title}\n\n| tutor | " + " | ".join(cols) + " |\n|" + "---|" * (len(cols) + 1) + "\n"
        for name, records in rows:
            m = metrics(records)
            text += f"| {name} | " + " | ".join(
                f"{m[c]:.0%}" if c == "success_rate" else f"{m[c]:.2f}" for c in cols) + " |\n"
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
