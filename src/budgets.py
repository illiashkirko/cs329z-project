"""The two budgets, read off finished runs (no API calls):
- steps: the best tutor found within the first N optimization steps;
- money: the best tutor found before the loop's spending reaches $X. A step counts only if
  the run's cost through the end of that step is at most $X. The cost of a step is every
  call it made (tutor, student, judge, Claude); the baseline evaluation, the same for every
  scope, doesn't count.
Also plots the best validation score so far against steps and against dollars.

Usage: python -m src.budgets --runs r5_prompt_only r5_combined r5_code [--steps 5] [--money 5]
       [--name budgets] [--out final]
Writes runs/<out>/<name>.md and runs/<out>/<name>.png (at most 4 runs per plot).
"""

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt

from src import config

COLORS = ["#2a78d6", "#eb6834", "#2e9e5b", "#8a5cc2"]
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"


def load_history(run_dir: Path) -> list:
    """A run's history.json (one entry per step, step 0 = the baseline)."""
    path = run_dir / "history.json"
    if not path.exists():
        raise SystemExit(f"{run_dir} has no history.json (not a finished run)")
    return json.loads(path.read_text())


def curve(history: list) -> list:
    """(step, dollars spent after the baseline, current best entry) after each step."""
    best, spent = history[0], 0.0
    points = [(0, 0.0, best)]
    for h in history[1:]:
        spent += h["cost"]
        if h["accepted"]:
            best = h
        points.append((h["iter"], spent, best))
    return points


def pick(history: list, steps=None, money=None) -> tuple:
    """The best tutor within the budget: (history entry, steps used, dollars used)."""
    within = [p for p in curve(history)
              if (steps is None or p[0] <= steps) and (money is None or p[1] <= money + 1e-9)]
    step, spent, best = within[-1]
    return best, step, spent


def warnings(name: str, history: list, steps: int, money: float) -> list:
    """Budgets a run doesn't reach, so its result there would be cut short."""
    last_step, spent, _ = curve(history)[-1]
    out = []
    if last_step < steps:
        out.append(f"{name} has only {last_step} steps, fewer than the step budget of {steps}")
    if spent < money:
        out.append(f"{name} stopped after spending ${spent:.2f}, less than the money budget of ${money:.2f}")
    return out


def plot(runs: dict, steps: int, money: float, out: Path):
    """The best validation score so far against steps and against dollars, one line per run."""
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), dpi=150, sharey=True)
    for (name, history), color in zip(runs.items(), COLORS):
        points = curve(history)
        best = [p[2]["val"] for p in points]
        axes[0].step([p[0] for p in points], best, where="post", color=color, linewidth=2, label=name)
        axes[1].step([p[1] for p in points], best, where="post", color=color, linewidth=2, label=name)
    for ax, budget, xlabel in [(axes[0], steps, "Optimization steps"),
                               (axes[1], money, "Dollars spent (after the baseline)")]:
        ax.axvline(budget, color=MUTED, linestyle="--", linewidth=1)
        ax.set_xlabel(xlabel, color=MUTED)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(GRID)
        ax.tick_params(colors=MUTED)
    axes[0].set_ylabel("Best validation score so far (1–5)", color=MUTED)
    axes[0].set_title(f"Step budget ({steps} steps, dashed)", color=INK, loc="left", fontsize=11)
    axes[1].set_title(f"Money budget (${money:.2f}, dashed)", color=INK, loc="left", fontsize=11)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=len(labels), frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(out)
    plt.close(fig)


def table(runs: dict, steps: int, money: float) -> str:
    """Markdown table of each run's best tutor within the step and the money budget."""
    text = (f"# Budgets: {steps} steps, ${money:.2f}\n\n"
            "Validation scores from the optimization judge. Dollars exclude the baseline.\n\n"
            "| run | steps run | dollars spent | best within the step budget | "
            "best within the money budget |\n|---|---|---|---|---|\n")
    for name, history in runs.items():
        last_step, spent, _ = curve(history)[-1]
        s_best, _, s_cost = pick(history, steps=steps)
        m_best, m_steps, m_cost = pick(history, money=money)
        text += (f"| {name} | {last_step} | ${spent:.2f} | "
                 f"{s_best['version']}: {s_best['val']:.2f} (${s_cost:.2f}) | "
                 f"{m_best['version']}: {m_best['val']:.2f} ({m_steps} steps) |\n")
    return text


def main():
    """Write <name>.md and <name>.png for the given runs and budgets."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", nargs="+", required=True, help="run ids in runs/")
    parser.add_argument("--steps", type=int, default=config.STEP_BUDGET)
    parser.add_argument("--money", type=float, default=config.MONEY_BUDGET)
    parser.add_argument("--name", default="budgets", help="output file names")
    parser.add_argument("--out", default="final", help="output folder in runs/")
    args = parser.parse_args()
    if len(args.runs) > len(COLORS):
        parser.error(f"at most {len(COLORS)} runs per plot")
    runs = {run_id: load_history(config.RUNS_DIR / run_id) for run_id in args.runs}
    out = config.RUNS_DIR / args.out
    out.mkdir(parents=True, exist_ok=True)
    text = table(runs, args.steps, args.money)
    for w in [w for name, h in runs.items() for w in warnings(name, h, args.steps, args.money)]:
        text += f"\nWarning: {w}."
    (out / f"{args.name}.md").write_text(text + "\n")
    plot(runs, args.steps, args.money, out / f"{args.name}.png")
    print(text)


if __name__ == "__main__":
    main()
