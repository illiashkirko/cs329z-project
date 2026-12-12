"""Figures and the budget table for the paper, from the round-5 runs and their held-out results
(no API calls).

    python -m src.figures [--out report/figures]

Writes tab_budgets.md and tab_budgets.tex (LaTeX, booktabs): held-out judge-score gain and
student success of each mode's best tutor within every step budget and money budget.
Writes a .png of each figure (300 dpi; the paper includes the PNGs):
  fig_budget_steps, fig_budget_money  the table's numbers as lines: held-out gain over the
                   original prompt and student success of each mode's best tutor within every
                   step budget (1-8) and every whole-dollar money budget
  fig_talk_gain    for a talk: one bar per mode, the held-out gain over the original prompt of
                   its best tutor with the max step budget
  fig_training     validation score of each step's candidate (kept or not) and of the current
                   tutor, rerun at every step
  fig_answers      students who reached the correct answer on their own, without the tutor
                   stating it first (no tutor, original prompt, each mode's best tutor with the
                   max step budget)
  fig_dimensions   held-out gain per rubric dimension of each mode's best tutor with the max
                   step budget
  fig_tutor_ablations  held-out tutor ablations of combined v2 and code v4 (one component of
                   the found tutor removed), the three largest drops per tutor (python -m
                   src.tutor_ablations first); * marks a change whose 95% interval excludes 0.
                   tab_tutor_ablations.md/.tex has the same numbers as a table.
  fig_optimizer_ablations  held-out gain of the best tutor within 5 steps found by the full
                   optimizer (r5_code) and by the code-mode optimizer with one part removed
                   (loop.ABLATIONS: memory, judge comments, validation gate); * as above.
                   tab_optimizer_ablations.md/.tex has their judge scores, change against
                   the full optimizer and success.
Gains are paired by problem against the original prompt. Style: one look for every figure,
after recent papers in the area (GEPA, OPRO, TextGrad): plain axes with outward ticks, no grid,
bold panel letters, a dashed gray baseline, one legend per figure.
"""

import argparse
import math
from pathlib import Path
from statistics import fmean

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

from src import budgets, config, heldout  # noqa: E402
from src.analysis import paired, tutor_states_answer  # noqa: E402
from src.data import load_split, read_jsonl  # noqa: E402

FINAL = config.RUNS_DIR / "final_r5"
# (run, label, color, marker): categorical slots 1-3, validated all-pairs for colour vision
# deficiency; the marker is a second channel for grayscale print
# Labels: the free rewrite (prompt_only), the EM rewrite (combined) and the code rewrite (code)
MODES = [("r5_prompt_only", "Free", "#257de0", "o"),
         ("r5_combined", "EM", "#00b894", "^"),
         ("r5_code", "Code", "#f47230", "s")]
INK, BASELINE = "#222222", "#8c8c8c"
FULL_WIDTH = 5.5  # inches, the ICLR text width

plt.rcParams.update({
    "font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
    "font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8, "xtick.labelsize": 7,
    "ytick.labelsize": 7, "legend.fontsize": 7.5, "text.color": INK, "axes.labelcolor": INK,
    "axes.edgecolor": INK, "axes.linewidth": 0.6, "xtick.color": INK, "ytick.color": INK,
    "xtick.direction": "out", "ytick.direction": "out", "xtick.major.size": 2.5,
    "ytick.major.size": 2.5, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": False,
    "axes.titlelocation": "left", "axes.titlepad": 4, "lines.linewidth": 1.4,
    "lines.markersize": 4.5, "legend.frameon": False, "legend.handlelength": 1.8,
    "legend.columnspacing": 1.4, "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02,
})
MARK = {"markeredgecolor": "white", "markeredgewidth": 0.6}  # a thin ring where markers overlap


def records(name: str) -> list:
    """Held-out records of a baseline: "original_prompt" or "no_tutor"."""
    return read_jsonl(FINAL / f"heldout_{name}.jsonl")


def tutor_records(run: str, version: str) -> list:
    """Held-out records of one of a run's tutors (v0 is the original prompt)."""
    return read_jsonl(heldout.heldout_path(FINAL, config.RUNS_DIR / run, version))


def history(run: str) -> list:
    """A run's history.json: one entry per step."""
    return budgets.load_history(config.RUNS_DIR / run)


def gain(a: list, b: list, dim: str = "overall") -> tuple:
    """Mean and 95% half-width of a - b on `dim`, paired by problem."""
    if dim == "overall":
        mean, half, _ = paired(a, b)
        return mean, half
    sb = {r["scenario_id"]: r["scores"][dim] for r in b if r["scores"]}
    d = [r["scores"][dim] - sb[r["scenario_id"]] for r in a if r["scores"] and r["scenario_id"] in sb]
    m = fmean(d)
    return m, 1.96 * (sum((x - m) ** 2 for x in d) / (len(d) - 1) / len(d)) ** 0.5


def success(rs: list) -> float:
    """Student success rate in percent."""
    return 100 * fmean(r["success"] for r in rs)


def save(fig, out: Path, name: str):
    """Write the figure as <name>.png."""
    fig.savefig(out / f"{name}.png", dpi=300)
    plt.close(fig)


def letter(ax, text: str, title: str = ""):
    """Bold panel letter above the axes' top-left corner, with an optional short title."""
    ax.annotate(text, (0, 1), xycoords="axes fraction", xytext=(0, 5), textcoords="offset points",
                fontweight="bold", fontsize=8.5, va="bottom")
    if title:
        ax.annotate(title, (0, 1), xycoords="axes fraction", xytext=(11, 5),
                    textcoords="offset points", va="bottom")


def legend(fig, baseline: str = "", y: float = 1.0):
    """One legend for the figure, above the panels: the modes and, optionally, the baseline."""
    handles = [Line2D([], [], color=c, marker=m, label=label, **MARK) for _, label, c, m in MODES]
    if baseline:
        handles.append(Line2D([], [], color=BASELINE, linestyle="--", linewidth=0.9, label=baseline))
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, y), ncol=len(handles))


def baseline(ax, y: float, vertical: bool = False):
    """A dashed gray reference line (the original prompt)."""
    (ax.axvline if vertical else ax.axhline)(y, color=BASELINE, linestyle="--", linewidth=0.9, zorder=1)


def budget_cells(hist: dict, base: list, **budget) -> dict:
    """{run: (version, gain, 95% half-width, success)} of each run's best tutor within a budget
    (steps=N or money=X), on held-out, paired by problem against the original prompt."""
    cells = {}
    for run, h in hist.items():
        version = budgets.pick(h, **budget)[0]["version"]
        rs = tutor_records(run, version)
        cells[run] = (version, *gain(rs, base), success(rs))
    return cells


def table_budgets(out: Path):
    """tab_budgets.md and .tex: each mode's best tutor within every step budget (1-8) and every
    whole-dollar money budget (consecutive budgets with the same tutors merged): its held-out
    gain over the original prompt (* = 95% interval excludes 0) and student success."""
    base, none = records("original_prompt"), records("no_tutor")
    hist = {run: history(run) for run, *_ in MODES}
    rows = [("Step budget", f"{s}", budget_cells(hist, base, steps=s)) for s in range(1, 9)]
    top = math.ceil(max(budgets.curve(h)[-1][1] for h in hist.values()))
    groups = []  # [first dollar, last dollar, cells]
    for dollars in range(1, top + 1):
        cells = budget_cells(hist, base, money=dollars)
        if groups and [c[0] for c in groups[-1][2].values()] == [c[0] for c in cells.values()]:
            groups[-1][1] = dollars
        else:
            groups.append([dollars, dollars, cells])
    for first, last, cells in groups:
        label = (f"${first}" if first == last else f"${first} or more" if last == top
                 else f"${first}-{last}")
        rows.append(("Money budget", label, cells))

    def gain_text(cell, star="*"):
        version, m, half, _ = cell
        return f"{m:+.2f}{star if abs(m) > half else ''} ({version})"

    names = [label for _, label, _, _ in MODES]
    md = ("| Budget | " + " | ".join(f"{n}: Δ judge (tutor) | {n}: success" for n in names)
          + " |\n|---|" + "---|---|" * len(MODES) + "\n")
    tex = ["\\begin{tabular}{l" + "rr" * len(MODES) + "}", "\\toprule",
           " & " + " & ".join(f"\\multicolumn{{2}}{{c}}{{{n}}}" for n in names) + " \\\\",
           " ".join(f"\\cmidrule(lr){{{2 * k + 2}-{2 * k + 3}}}" for k in range(len(MODES))),
           "Budget" + " & $\\Delta$ judge & Success" * len(MODES) + " \\\\"]
    block = None
    for name, label, cells in rows:
        if name != block:
            md += f"| **{name}** |" + " |" * (2 * len(MODES)) + "\n"
            tex += ["\\midrule", f"\\multicolumn{{{1 + 2 * len(MODES)}}}{{l}}{{\\emph{{{name}}}}} \\\\"]
            block = name
        md += f"| {label} | " + " | ".join(f"{gain_text(c)} | {c[3]:.0f}%" for c in cells.values()) + " |\n"
        tex.append(label.replace("$", "\\$") + " & " + " & ".join(
            f"{gain_text(c, '$^*$')} & {c[3]:.0f}\\%" for c in cells.values()) + " \\\\")
    tex += ["\\bottomrule", "\\end{tabular}"]
    note = (f"Held-out (50 problems): each mode's best tutor within the budget (vN = kept at step N; "
            f"v0 = the original prompt). Δ judge = gain in overall judge score over the original "
            f"prompt, paired by problem; * = 95% interval excludes 0. Original prompt: judge "
            f"{fmean(r['overall'] for r in base if r['scores']):.2f}, success {success(base):.0f}%; "
            f"no tutor: judge {fmean(r['overall'] for r in none if r['scores']):.2f}, success "
            f"{success(none):.0f}%. Money = the loop's spending after the shared baseline.")
    (out / "tab_budgets.md").write_text(md + "\n" + note + "\n")
    (out / "tab_budgets.tex").write_text("% needs \\usepackage{booktabs}\n% " + note + "\n"
                                         + "\n".join(tex) + "\n")


def budget_curves(out: Path, name: str, budgets_: list, ticks: list, xlabel: str, key: str):
    """Two panels against a budget: held-out gain over the original prompt (a) and student
    success (b) of each mode's best tutor within the budget (as in tab_budgets)."""
    base = records("original_prompt")
    hist = {run: history(run) for run, *_ in MODES}
    cells = [budget_cells(hist, base, **{key: b}) for b in budgets_]
    fig, axes = plt.subplots(1, 2, figsize=(FULL_WIDTH, 1.9))
    for run, label, color, marker in MODES:
        for ax, k in zip(axes, (1, 3)):  # cell: (version, gain, half-width, success)
            ax.plot(budgets_, [c[run][k] for c in cells], color=color, marker=marker, zorder=3,
                    label=label, **MARK)
    baseline(axes[0], 0)
    baseline(axes[1], success(base))
    letter(axes[0], "a", "Held-out Δ judge vs. original prompt")
    letter(axes[1], "b", "Held-out student success (%)")
    for ax in axes:
        ax.set_xticks(budgets_)
        ax.set_xticklabels(ticks)
        ax.set_xlim(budgets_[0] - 0.4, budgets_[-1] + 0.4)
        ax.set_xlabel(xlabel)
    axes[0].set_ylabel("Δ judge score")
    axes[1].set_ylabel("Success (%)")
    legend(fig, baseline="Original prompt")
    fig.tight_layout(w_pad=2.0)
    save(fig, out, name)


def fig_budget_steps(out: Path):
    """Held-out gain and success of each mode's best tutor within each step budget."""
    steps = list(range(1, 9))
    budget_curves(out, "fig_budget_steps", steps, [str(s) for s in steps], "Step budget", "steps")


def fig_budget_money(out: Path):
    """Held-out gain and success of each mode's best tutor within each whole-dollar budget."""
    top = math.ceil(max(budgets.curve(history(run))[-1][1] for run, *_ in MODES))
    dollars = list(range(1, top + 1))
    budget_curves(out, "fig_budget_money", dollars, [f"${d}" for d in dollars],
                  "Money budget", "money")


def fig_talk_gain(out: Path):
    """For a talk: one bar per mode with the held-out gain over the original prompt of its best
    tutor with the max step budget, the value above each bar and no y axis."""
    base = records("original_prompt")
    steps = max(history(run)[-1]["iter"] for run, *_ in MODES)
    with plt.rc_context({"font.size": 15, "axes.titlesize": 14, "xtick.labelsize": 15}):
        fig, ax = plt.subplots(figsize=(6.0, 4.4))
        for i, (run, label, color, _) in enumerate(MODES):
            m = gain(tutor_records(run, max_step_pick(run)), base)[0]
            ax.bar(i, m, 0.62, color=color)
            ax.text(i, m + 0.012, f"{m:+.2f}", ha="center", va="bottom")
        ax.set_xticks(range(len(MODES)))
        ax.set_xticklabels([label for _, label, _, _ in MODES])
        ax.tick_params(axis="x", length=0, pad=8)
        ax.set_yticks([])
        for side in ("left", "bottom"):
            ax.spines[side].set_visible(False)
        ax.set_title(f"Held-out gain over original prompt ({steps} steps)", loc="center", pad=18)
        save(fig, out, "fig_talk_gain")


def fig_training(out: Path):
    """One panel per mode: the validation score of each step's candidate (filled if kept) and of
    the current tutor, rerun at every step with the candidate's seed; a candidate is kept if it
    beats that rerun."""
    fig, axes = plt.subplots(1, 3, figsize=(FULL_WIDTH, 1.75), sharey=True)
    for ax, text, (run, label, color, marker) in zip(axes, "abc", MODES):
        steps = history(run)
        current = [(0, steps[0]["val"])] + [(h["iter"], h["val_current"]) for h in steps[1:]]
        ax.plot(*zip(*current), color=BASELINE, linewidth=1.0, marker="o", markersize=2.5,
                zorder=2)
        for h in steps[1:]:
            ax.plot(h["iter"], h["val"], marker=marker, markersize=5, linestyle="none", zorder=3,
                    color=color if h["accepted"] else "white", markeredgecolor=color,
                    markeredgewidth=1.0)
        letter(ax, text, label)
        ax.set_xticks(range(0, 9))
        ax.set_xlim(-0.4, 8.6)
        ax.set_xlabel("Step")
    axes[0].set_ylabel("Validation score")
    handles = [Line2D([], [], marker="o", linestyle="none", color=INK, markersize=5, label="Kept"),
               Line2D([], [], marker="o", linestyle="none", color="white", markeredgecolor=INK,
                      markeredgewidth=1.0, markersize=5, label="Not kept"),
               Line2D([], [], color=BASELINE, linewidth=1.0, marker="o", markersize=2.5,
                      label="Current tutor")]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3)
    fig.tight_layout(w_pad=0.8)
    save(fig, out, "fig_training")


def max_step_pick(run: str) -> str:
    """The version of a run's best tutor within all its steps (the max step budget)."""
    steps = history(run)
    return budgets.pick(steps, steps=steps[-1]["iter"])[0]["version"]


def fig_answers(out: Path):
    """Students who reached the correct answer on their own: solved, and no tutor message gave
    the answer before a student message did. For the baselines and each mode's best tutor with
    the max step budget."""
    problems = {str(s["id"]): s for s in load_split("heldout")}
    rows = [("No tutor", records("no_tutor"), BASELINE),
            ("Original prompt", records("original_prompt"), BASELINE)]
    for run, label, color, _ in MODES:
        rows.append((label, tutor_records(run, max_step_pick(run)), color))
    fig, ax = plt.subplots(figsize=(FULL_WIDTH, 1.6))
    for i, (_, rs, color) in enumerate(rows):
        alone = 100 * fmean(r["success"] and not tutor_states_answer(r, problems[str(r["scenario_id"])])
                            for r in rs)
        ax.barh(i, alone, 0.62, color=color, zorder=2)
        ax.text(alone - 1.5, i, f"{alone:.0f}%", ha="right", va="center", color="white",
                fontsize=7, fontweight="bold", zorder=3)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in rows])
    ax.invert_yaxis()
    ax.tick_params(axis="y", length=0)
    ax.set_xlim(0, 100)
    ax.set_xlabel("Students who reached the correct answer on their own (%)")
    fig.tight_layout()
    save(fig, out, "fig_answers")


def fig_dimensions(out: Path):
    """Held-out gain per rubric dimension of each mode's best tutor with the max step budget."""
    base = records("original_prompt")
    dims = ["overall", *config.RUBRIC_DIMS]
    names = {"overall": "Overall", "math_correctness": "Math correctness",
             "scaffolding": "Scaffolding", "misconception": "Misconception", "adaptation": "Adaptation"}
    fig, ax = plt.subplots(figsize=(FULL_WIDTH, 1.75))
    width = 0.25
    for k, (run, label, color, _) in enumerate(MODES):
        version = max_step_pick(run)
        rs = tutor_records(run, version)
        ax.bar([i + (k - 1) * width for i in range(len(dims))],
               [gain(rs, base, d)[0] for d in dims], width * 0.9, color=color, zorder=2,
               label=label)
    ax.axhline(0, color=INK, linewidth=0.6, zorder=3)
    ax.set_xticks(range(len(dims)))
    ax.set_xticklabels([names[d] for d in dims])
    ax.tick_params(axis="x", length=0)
    ax.set_ylabel("Δ judge score")
    ax.set_title("Best tutor with max step budget")
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1), ncol=3, handlelength=1.0,
              borderaxespad=0)
    fig.tight_layout()
    save(fig, out, "fig_dimensions")


# per ablated tutor: (mode label, run, version, file prefix in runs/final_r5/tutor_ablations,
# panel title, {variant: label}). The three variants with the largest held-out drop per tutor;
# the rest are in runs/final_r5/tutor_ablations/tutor_ablations.md.
TUTOR_ABLATIONS = [("EM", "r5_combined", "v2", "combined_v2", "one setting removed",
              {"keep_diagnose": "Diagnose first wrong step", "keep_verify": "Verify claims",
               "keep_ending": "Confirm and stop"}),
             ("Code", "r5_code", "v4", "code_v4", "one part removed",
              {"no_diagnosis": "Diagnosis call", "no_status": "Status block",
               "no_output_check": "Output check and redraft"})]


def ablation_rows(run: str, version: str, prefix: str, labels: dict) -> tuple:
    """(full tutor's records, [(label, records, Δ vs full, 95% half-width)]), largest drop first."""
    full = tutor_records(run, version)
    rows = [(label, rs, *gain(rs, full)) for name, label in labels.items()
            for rs in [read_jsonl(FINAL / "tutor_ablations" / f"heldout_{prefix}_{name}.jsonl")]]
    return full, sorted(rows, key=lambda r: r[2])


def judge(rs: list) -> float:
    """Mean overall judge score."""
    return fmean(r["overall"] for r in rs if r["scores"])


def fig_tutor_ablations(out: Path):
    """Held-out change when one component is removed, against the full tutor."""
    colors = {run: color for run, _, color, _ in MODES}
    fig, axes = plt.subplots(2, 1, figsize=(FULL_WIDTH, 2.0), sharex=True)
    for ax, text, (mode, run, version, prefix, title, labels) in zip(axes, "ab", TUTOR_ABLATIONS):
        _, rows = ablation_rows(run, version, prefix, labels)
        for i, (_, _, m, half) in enumerate(rows):
            ax.barh(i, m, 0.6, color=colors[run], zorder=2)
            if m + half < 0 or m - half > 0:
                ax.text(m - 0.01 if m < 0 else m + 0.01, i, "*", ha="right" if m < 0 else "left",
                        va="center", fontsize=9)
        ax.axvline(0, color=INK, linewidth=0.6, zorder=3)
        ax.set_yticks(range(len(rows)))
        ax.set_yticklabels([r[0] for r in rows])
        ax.invert_yaxis()  # largest drop on top
        ax.tick_params(axis="y", length=0)
        letter(ax, text, f"{mode}: {title}")
    axes[1].set_xlabel("Δ held-out judge score vs the full tutor")
    fig.tight_layout(h_pad=0.6)
    save(fig, out, "fig_tutor_ablations")


def table_tutor_ablations(out: Path):
    """tab_tutor_ablations.md and .tex: the same ablations as fig_tutor_ablations, with the full tutor's
    held-out judge score and success, and each variant's change against it."""
    md = "| Tutor | Removed | Judge | Δ judge vs full | Success |\n|---|---|---|---|---|\n"
    tex = ["\\begin{tabular}{llrrr}", "\\toprule",
           "Tutor & Removed & Judge & $\\Delta$ vs full & Success \\\\"]
    for mode, run, version, prefix, _, labels in TUTOR_ABLATIONS:
        full, rows = ablation_rows(run, version, prefix, labels)
        md += f"| **{mode}** | Nothing (full tutor) | {judge(full):.2f} | | {success(full):.0f}% |\n"
        tex += ["\\midrule", f"{mode} & Nothing (full tutor) & {judge(full):.2f} & & "
                               f"{success(full):.0f}\\% \\\\"]
        for label, rs, m, half in rows:
            star = abs(m) > half
            md += f"| | {label} | {judge(rs):.2f} | {m:+.2f}{'*' if star else ''} | {success(rs):.0f}% |\n"
            tex.append(f" & {label} & {judge(rs):.2f} & {m:+.2f}{'$^*$' if star else ''} & "
                       f"{success(rs):.0f}\\% \\\\")
    tex += ["\\bottomrule", "\\end{tabular}"]
    note = ("Held-out (50 problems): each mode's tutor with one component removed. EM: its "
            "tutor kept at step 2, one setting's instruction deleted. Code: its tutor kept at step 4, "
            "one part of its code switched off. Judge = overall judge score; Δ = change against the "
            "full tutor, paired by problem; * = 95% interval excludes 0; success = share of "
            "students who reached the correct answer.")
    (out / "tab_tutor_ablations.md").write_text(md + "\n" + note + "\n")
    (out / "tab_tutor_ablations.tex").write_text("% needs \\usepackage{booktabs}\n% " + note + "\n"
                                           + "\n".join(tex) + "\n")


# optimizer ablations (src/loop.py ABLATIONS): (run, label), each compared at the same step
# budget with the full optimizer, r5_code. The runs are made with the commands in src/loop.py.
OPTIMIZER_ABLATIONS = [("r5_code", "Full optimizer"), ("r5_code_no_past", "No memory"),
                       ("r5_code_no_comments", "No judge comments"),
                       ("r5_code_no_val_gate", "No validation gate")]
ABLATION_STEPS = 5


def optimizer_rows() -> list:
    """Per optimizer: (label, kept versions, pick's records, Δ vs original prompt and its
    half-width, Δ vs the full optimizer's pick and its half-width, dollars) within
    ABLATION_STEPS steps."""
    base = records("original_prompt")
    rows, full = [], None
    for run, label in OPTIMIZER_ABLATIONS:
        steps = history(run)
        kept = [h["version"] for h in steps[1:ABLATION_STEPS + 1] if h["accepted"]]
        pick = budgets.pick(steps, steps=ABLATION_STEPS)[0]["version"]
        rs = tutor_records(run, pick)
        full = rs if full is None else full
        rows.append((label, kept, rs, *gain(rs, base), *gain(rs, full),
                     budgets.curve(steps)[ABLATION_STEPS][1]))
    return rows


def fig_optimizer_ablations(out: Path):
    """Held-out gain over the original prompt of each optimizer's best tutor within 5 steps."""
    rows = optimizer_rows()
    color = next(c for run, _, c, _ in MODES if run == "r5_code")
    fig, ax = plt.subplots(figsize=(FULL_WIDTH, 1.45))
    for i, (_, _, _, m, half, *_) in enumerate(rows):
        # the full optimizer solid, the ablations in a light tint of the same colour
        ax.barh(i, m, 0.6, color=color if i == 0 else color + "80", zorder=2)
        if m - half > 0 or m + half < 0:
            ax.text(m + 0.008, i, "*", ha="left", va="center", fontsize=9)
    ax.axvline(0, color=INK, linewidth=0.6, zorder=3)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in rows])
    ax.invert_yaxis()
    ax.tick_params(axis="y", length=0)
    ax.set_xlabel(f"Δ held-out judge score vs the original prompt (best tutor within "
                  f"{ABLATION_STEPS} steps)")
    fig.tight_layout()
    save(fig, out, "fig_optimizer_ablations")


def table_optimizer_ablations(out: Path):
    """tab_optimizer_ablations.md and .tex: each optimizer's best tutor within ABLATION_STEPS
    steps: its held-out judge score, its change against the full optimizer's tutor (paired by
    problem) and student success."""
    md = "| Optimizer | Judge score | Δ vs full | Success |\n|---|---|---|---|\n"
    tex = ["\\begin{tabular}{lrrr}", "\\toprule",
           "Meta-agent & Judge score & $\\Delta$ vs full & Success \\\\", "\\midrule"]
    for k, (label, _, rs, _, _, mf, _, _) in enumerate(optimizer_rows()):
        vs_full = "" if k == 0 else f"{mf:+.2f}"
        md += f"| {label} | {judge(rs):.2f} | {vs_full} | {success(rs):.0f}% |\n"
        tex.append(f"{label} & {judge(rs):.2f} & {vs_full and f'${vs_full}$'} & "
                   f"{success(rs):.0f}\\% \\\\")
    tex += ["\\bottomrule", "\\end{tabular}"]
    note = (f"Held-out (50 problems): the best tutor within {ABLATION_STEPS} steps of the "
            "code-mode optimizer, full or with one part removed (one run each). No memory: Claude "
            "doesn't see its earlier proposals and their scores. No judge comments: it sees the "
            "scores and transcripts but not the judge's written comments. No validation gate: "
            "every candidate that passes the code checks is kept, without validation. Judge score "
            "= overall judge score; Δ vs full = change against the full optimizer's tutor, paired "
            "by problem; success = share of students who reached the correct answer.")
    (out / "tab_optimizer_ablations.md").write_text(md + "\n" + note + "\n")
    (out / "tab_optimizer_ablations.tex").write_text("% needs \\usepackage{booktabs}\n% " + note
                                                     + "\n" + "\n".join(tex) + "\n")


def main():
    """Draw every figure into --out."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="report/figures", help="output folder")
    args = parser.parse_args()
    needed = [FINAL / "heldout_original_prompt.jsonl", FINAL / "tutor_ablations",
              *(config.RUNS_DIR / run / "history.json" for run, *_ in MODES),
              *(config.RUNS_DIR / run / "history.json" for run, _ in OPTIMIZER_ABLATIONS)]
    missing = [str(p) for p in needed if not p.exists()]
    if missing:
        raise SystemExit("The figures are drawn from the round-5 results; missing: "
                         + ", ".join(missing))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for make in [table_budgets, table_optimizer_ablations, table_tutor_ablations, fig_budget_steps,
                 fig_budget_money, fig_talk_gain, fig_training, fig_answers, fig_dimensions,
                 fig_optimizer_ablations, fig_tutor_ablations]:
        make(out)
        print(f"{out}/{make.__name__.replace('table_', 'tab_')}")


if __name__ == "__main__":
    main()
