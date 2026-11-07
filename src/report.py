"""Report for a finished run: summary tables, val curve, prompt diff, example transcripts.
Makes no API calls.

Usage: python -m src.report --run-id prompt_only        (a run in runs/)
       python -m src.report --run-dir examples/prompt_only
"""

import argparse
import difflib
import json
import re
from pathlib import Path

import matplotlib.pyplot as plt

from src import config
from src.conversation import format_transcript
from src.data import load_split, read_jsonl
from src.evaluate import metrics

BLUE, ORANGE = "#2a78d6", "#eb6834"
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"


def write_summary(run_dir: Path, history: list, out: Path):
    """summary.md: metrics of every val and opt evaluation in the run."""
    cols = ["overall", *config.RUBRIC_DIMS, "success_rate", "mean_turns", "tokens", "cost"]
    formats = {"success_rate": "{:.0%}", "tokens": "{:,}", "cost": "${:.2f}"}
    tables = {
        "Validation split: baseline and each iteration's candidate":
            [(h["iter"], h["version"], "baseline" if h["iter"] == 0 else ("yes" if h["accepted"] else "no"),
              f"iter{h['iter']}_val.jsonl") for h in history],
        "Optimization split: the current prompt each iteration (input to the improver)":
            [(h["iter"], h["parent"], "-", f"iter{h['iter']}_opt.jsonl") for h in history[1:]],
    }
    text = "# Run summary\n"
    for title, rows in tables.items():
        text += (f"\n## {title}\n\n| iter | version | accepted | " + " | ".join(cols) + " |\n"
                 + "|" + "---|" * (len(cols) + 3) + "\n")
        for it, version, accepted, filename in rows:
            m = metrics(read_jsonl(run_dir / filename))
            cells = [formats.get(c, "{:.2f}").format(m[c]) for c in cols]
            text += f"| {it} | {version} | {accepted} | " + " | ".join(cells) + " |\n"
    (out / "summary.md").write_text(text)


def plot_val_curve(history: list, out: Path):
    """val_curve.png: candidate val scores and the accepted-best line over iterations."""
    iters = [h["iter"] for h in history]
    best, b = [], None
    for h in history:
        b = h["val"] if h["accepted"] else b
        best.append(b)
    accepted = [h for h in history if h["accepted"]]
    rejected = [h for h in history if not h["accepted"]]

    fig, ax = plt.subplots(figsize=(6, 3.6), dpi=150)
    ax.step(iters, best, where="post", color=BLUE, linewidth=2, label="Current best (accepted)")
    ax.plot([h["iter"] for h in accepted], [h["val"] for h in accepted], "o", color=ORANGE,
            markersize=8, zorder=3, label="Candidate (accepted)")
    ax.plot([h["iter"] for h in rejected], [h["val"] for h in rejected], "o", color=ORANGE,
            markerfacecolor="white", markeredgewidth=2, markersize=8, zorder=3,
            label="Candidate (rejected)")
    ax.annotate(f"{best[-1]:.2f}", (iters[-1], best[-1]), textcoords="offset points",
                xytext=(8, 0), va="center", color=INK, fontsize=9)

    ax.set_ylim(1, 5.1)  # full rubric scale, so small differences don't look large
    ax.set_yticks(range(1, 6))
    ax.set_xticks(iters, ["v0 (baseline)" if i == 0 else f"iter {i}" for i in iters])
    ax.set_ylabel("Mean judge score on val (1–5)", color=MUTED)
    ax.set_title("Validation score over iterations", color=INK, loc="left", fontsize=11)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(GRID)
    ax.tick_params(colors=MUTED)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "val_curve.png")
    plt.close(fig)


def write_prompt_diff(run_dir: Path, history: list, out: Path):
    """prompt_diff.md: the first accepted change (or the first candidate if none was
    accepted), with the improver's analysis."""
    candidates = history[1:]
    if not candidates:
        return
    target = next((h for h in candidates if h["accepted"]), candidates[0])
    before = (run_dir / "prompts" / f"{target['parent']}.txt").read_text().splitlines()
    after = (run_dir / "prompts" / f"{target['version']}.txt").read_text().splitlines()
    diff = "\n".join(difflib.unified_diff(before, after, target["parent"], target["version"],
                                          lineterm=""))
    improver_output = (run_dir / f"improver_iter{target['iter']}.txt").read_text()
    analysis = re.search(r"<analysis>(.*?)</analysis>", improver_output, re.DOTALL)
    status = "accepted" if target["accepted"] else "rejected (no candidate was accepted)"
    (out / "prompt_diff.md").write_text(
        f"# Prompt diff: {target['parent']} → {target['version']} ({status})\n\n"
        f"Val score: {target['val_current']:.2f} → {target['val']:.2f}\n\n"
        f"## Diff\n\n```diff\n{diff}\n```\n\n"
        "## Before\n\n```\n" + "\n".join(before) + "\n```\n\n"
        "## After\n\n```\n" + "\n".join(after) + "\n```\n\n"
        f"## Improvement agent's analysis\n\n{analysis.group(1).strip() if analysis else ''}\n")


def write_examples(run_dir: Path, history: list, out: Path):
    """examples.md: the best prompt's highest-scoring success and the baseline's
    lowest-scoring transcript, both on val."""
    best = [h for h in history if h["accepted"]][-1]
    best_records = [r for r in read_jsonl(run_dir / f"iter{best['iter']}_val.jsonl") if r["scores"]]
    base_records = [r for r in read_jsonl(run_dir / "iter0_val.jsonl") if r["scores"]]
    scenarios = {s["id"]: s for s in load_split("val")}
    examples = [
        (f"Good: best prompt ({best['version']}), highest-scoring success",
         max(best_records, key=lambda r: (r["success"], r["overall"]))),
        ("Failure: baseline (v0), lowest score",
         min(base_records, key=lambda r: (r["overall"], r["success"])))]
    text = "# Example transcripts (val split)\n"
    for title, r in examples:
        scn = scenarios[r["scenario_id"]]
        scores = ", ".join(f"{d} {r['scores'][d]}" for d in config.RUBRIC_DIMS)
        text += (f"\n## {title}\n\n"
                 f"- Scenario {r['scenario_id']}, prompt {r['prompt_version']}\n"
                 f"- Problem: {scn['problem']}\n"
                 f"- Misconception: {scn['misconception']}\n"
                 f"- Overall {r['overall']:.2f} ({scores}); success: {r['success']}; turns: {r['n_turns']}\n"
                 f"- Judge comment: {r['comment']}\n\n"
                 f"```\n{format_transcript(r['messages'])}\n```\n")
    (out / "examples.md").write_text(text)


def main():
    parser = argparse.ArgumentParser()
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--run-id", help="a run in runs/")
    where.add_argument("--run-dir", type=Path, help="any run folder")
    args = parser.parse_args()
    run_dir = args.run_dir or config.RUNS_DIR / args.run_id
    history = json.loads((run_dir / "history.json").read_text())
    out = run_dir / "report"
    out.mkdir(exist_ok=True)
    write_summary(run_dir, history, out)
    plot_val_curve(history, out)
    write_prompt_diff(run_dir, history, out)
    write_examples(run_dir, history, out)
    print(f"report written to {out}")


if __name__ == "__main__":
    main()
