"""Analysis of finished runs, from their saved files (no API calls):
- proposals: how many were kept, not kept, or wasted (failed the code checks), per run;
- every proposal's change on each validation dimension against the tutor it was compared
  with, to see which kinds of change move which scores;
- repeated evaluations of the same tutor on the same problems: how noisy one evaluation is;
- tokens and dollars per agent (tutor, student, judge, Claude), per run;
- code tutors: how many tutor-model calls each turn really made, and code crashes;
- held-out: each tutor minus the original prompt, paired by problem, with a 95% interval.

Usage: python -m src.analysis --runs r5_prompt_only r5_combined r5_code [--out final]
Writes runs/<out>/analysis.md, and reads the held-out files there (src/heldout.py --out).
"""

import argparse
import re
from statistics import fmean

from src import budgets, config
from src.data import read_jsonl
from src.evaluate import metrics

AGENTS = ["tutor", "student", "judge"]


def words_per_message(records: list) -> float:
    """Mean length of the tutor's messages, in words."""
    return fmean(len(m["content"].split()) for r in records for m in r["messages"]
                 if m["role"] == "tutor")


# a whole number in running text: not the 18 inside 180, 1.18 or x18
_WHOLE_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")


def mentions(text: str, number: float) -> bool:
    """Whether `number` is written in `text` (same relative tolerance as the success check)."""
    return any(abs(float(m.replace(",", "")) - number) <= 1e-4 * max(1, abs(number))
               for m in _WHOLE_NUMBER.findall(text) if m.replace(",", "").strip("-"))


def tutor_states_answer(record: dict, scn: dict) -> bool:
    """Whether a tutor message gives the correct answer before any student message contains it
    (e.g. "the correct answer is actually $138"). False when the problem text already contains
    the answer, since then a mention can't be told apart from quoting the problem."""
    if mentions(scn["problem"], scn["answer"]):
        return False
    for message in record["messages"]:
        if mentions(message["content"], scn["answer"]):
            return message["role"] == "tutor"
    return False


def val_records(run_dir, version: str, history: list) -> list:
    """The validation conversations of a run's tutor `version` (from the step that made it)."""
    i = next(h["iter"] for h in history if h["version"] == version)
    return read_jsonl(run_dir / f"iter{i}_val.jsonl")


def proposals_table(runs: dict) -> str:
    """Per run: steps, kept / not kept / wasted candidates, and how often a retry was needed."""
    text = ("| run | steps | kept | not kept | wasted (failed checks) | code retries used |\n"
            "|---|---|---|---|---|---|\n")
    for name, (run_dir, history) in runs.items():
        steps = history[1:]
        retries = sum((run_dir / f"improver_iter{h['iter']}_retry.txt").exists() for h in steps)
        text += (f"| {name} | {len(steps)} | {sum(h['accepted'] for h in steps)} | "
                 f"{sum(not h['accepted'] and not h.get('invalid') for h in steps)} | "
                 f"{sum(bool(h.get('invalid')) for h in steps)} | {retries} |\n")
    return text


def changes_table(name: str, run_dir, history: list) -> str:
    """Each proposal's validation metrics minus those of the tutor it was compared with."""
    cols = ["overall", *config.RUBRIC_DIMS]
    text = (f"\n### {name}\n\n| step | kept | vs | " + " | ".join(f"Δ {c}" for c in cols)
            + " | Δ success | Δ words per tutor message |\n|" + "---|" * (len(cols) + 5) + "\n")
    for h in history[1:]:
        if h.get("invalid"):
            text += f"| {h['iter']} | wasted | {h['parent']} |" + " – |" * (len(cols) + 2) + "\n"
            continue
        new = read_jsonl(run_dir / f"iter{h['iter']}_val.jsonl")
        rerun = run_dir / f"iter{h['iter']}_val_current.jsonl"  # runs that rerun the current tutor
        old = read_jsonl(rerun) if rerun.exists() else val_records(run_dir, h["parent"], history)
        mn, mo = metrics(new), metrics(old)
        text += (f"| {h['iter']} | {'yes' if h['accepted'] else 'no'} | {h['parent']} | "
                 + " | ".join(f"{mn[c] - mo[c]:+.2f}" for c in cols)
                 + f" | {mn['success_rate'] - mo['success_rate']:+.0%}"
                 + f" | {words_per_message(new) - words_per_message(old):+.0f} |\n")
    return text


def run_costs(run_dir, history: list) -> dict:
    """Tokens and dollars per agent over every conversation of the run, plus Claude."""
    out = {a: {"tokens": 0, "cost": 0.0} for a in [*AGENTS, "claude"]}
    for path in run_dir.glob("iter*_*.jsonl"):
        for r in read_jsonl(path):
            for agent in AGENTS:
                u = r["tokens"].get(agent, {})
                out[agent]["tokens"] += u.get("prompt_tokens", 0) + u.get("completion_tokens", 0)
                out[agent]["cost"] += u.get("cost", 0)
    for h in history[1:]:
        u = h.get("improver_tokens") or {}
        out["claude"]["tokens"] += u.get("prompt_tokens", 0) + u.get("completion_tokens", 0)
        out["claude"]["cost"] += u.get("cost", 0)
    return out


def costs_table(runs: dict) -> str:
    """Per run: tokens and dollars of each agent (tutor, student, judge, Claude), and per step."""
    agents = [*AGENTS, "claude"]
    text = ("| run | " + " | ".join(f"{a}: tokens | {a}: $" for a in agents)
            + " | total $ | $ per step |\n|" + "---|" * (2 * len(agents) + 3) + "\n")
    for name, (run_dir, history) in runs.items():
        c = run_costs(run_dir, history)
        total = sum(v["cost"] for v in c.values())
        per_step = sum(h["cost"] for h in history[1:]) / max(1, len(history) - 1)
        text += (f"| {name} | "
                 + " | ".join(f"{c[a]['tokens']:,} | {c[a]['cost']:.2f}" for a in agents)
                 + f" | {total:.2f} | {per_step:.2f} |\n")
    return text


def repeats_table(runs: dict) -> str:
    """Each step reruns the current tutor on the same optimization problems (and, in runs that
    rerun the current tutor, on the validation problems too), so a tutor kept for several
    steps has several independent scores: how much one evaluation varies."""
    text = ("| run | split | tutor | evaluations | mean overall | SD | min | max | mean success |\n"
            "|---|---|---|---|---|---|---|---|---|\n")
    for name, (run_dir, history) in runs.items():
        by_version = {}
        files = [("opt", run_dir / f"iter{h['iter']}_opt.jsonl") for h in history[1:]]
        if (run_dir / "iter1_val_current.jsonl").exists():  # the baseline is one more val run
            files.append(("val", run_dir / "iter0_val.jsonl"))
        files += [("val", run_dir / f"iter{h['iter']}_val_current.jsonl") for h in history[1:]]
        for split, path in files:
            if path.exists():
                records = read_jsonl(path)
                by_version.setdefault((split, records[0]["prompt_version"]), []).append(metrics(records))
        for (split, version), ms in by_version.items():
            if len(ms) < 2:
                continue
            scores = [m["overall"] for m in ms]
            mean = fmean(scores)
            sd = (sum((s - mean) ** 2 for s in scores) / (len(scores) - 1)) ** 0.5
            text += (f"| {name} | {split} | {version} | {len(ms)} | {mean:.2f} | {sd:.2f} | "
                     f"{min(scores):.2f} | {max(scores):.2f} | "
                     f"{fmean(m['success_rate'] for m in ms):.0%} |\n")
    return text


def paired(a: list, b: list) -> tuple:
    """Mean and 95% interval of a - b, paired over the problems both scored, and n."""
    sb = {r["scenario_id"]: r["overall"] for r in b if r["scores"]}
    diffs = [r["overall"] - sb[r["scenario_id"]] for r in a if r["scores"] and r["scenario_id"] in sb]
    mean = fmean(diffs)
    se = (sum((d - mean) ** 2 for d in diffs) / (len(diffs) - 1) / len(diffs)) ** 0.5
    return mean, 1.96 * se, len(diffs)


def heldout_table(final_dir) -> str:
    """Each held-out tutor (usual student) minus the original prompt, paired by problem."""
    base = final_dir / "heldout_original_prompt.jsonl"
    text = ("| tutor | Δ overall vs the original prompt | 95% interval | problems | Δ success |\n"
            "|---|---|---|---|---|\n")
    for path in sorted(final_dir.glob("heldout_*.jsonl")):
        stem = path.name[len("heldout_"):-len(".jsonl")]
        if path == base:
            continue
        a, b = read_jsonl(path), read_jsonl(base)
        mean, half, n = paired(a, b)
        text += (f"| {stem} | {mean:+.2f} | {mean - half:+.2f} to {mean + half:+.2f} | {n} | "
                 f"{fmean(r['success'] for r in a) - fmean(r['success'] for r in b):+.0%} |\n")
    return text


def code_table(run_dir, history: list) -> str:
    """Per code tutor: tutor-model calls per turn as measured in its val conversations (the
    code usually calls through helper functions, so counting call sites in the text says
    little), whether it keeps state across turns, crashes, and length."""
    text = ("| version | kept | tutor-model calls per turn: mean | max | uses `state` | "
            "crashed conversations | lines |\n|---|---|---|---|---|---|---|\n")
    for h in history:
        path = run_dir / "prompts" / f"{h['version']}.py"
        if h.get("invalid") or not path.exists():
            continue
        code = path.read_text()
        records = read_jsonl(run_dir / f"iter{h['iter']}_val.jsonl")
        calls = [len(m.get("calls", [None])) for r in records for m in r["messages"]
                 if m["role"] == "tutor"]
        uses_state = "yes" if re.search(r"\bstate\[|\bstate\.", code) else "no"
        text += (f"| {h['version']} | {'yes' if h['accepted'] else 'no'} | {fmean(calls):.2f} | "
                 f"{max(calls)} | {uses_state} | {sum('error' in r for r in records)} | "
                 f"{len(code.splitlines())} |\n")
    return text


def main():
    """Write analysis.md for the given runs (and their held-out results in --out)."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", nargs="+", required=True, help="run ids in runs/")
    parser.add_argument("--out", default="final", help="output folder in runs/")
    args = parser.parse_args()
    runs = {run_id: (config.RUNS_DIR / run_id, budgets.load_history(config.RUNS_DIR / run_id))
            for run_id in args.runs}
    text = "# Analysis of the runs\n\nValidation scores from the optimization judge.\n"
    text += "\n## Proposals\n\n" + proposals_table(runs)
    text += ("\n## What each proposal changed on validation\n\nEach row is a proposal's validation "
             "metrics minus those of the tutor it was compared with (vs).\n")
    for name, (run_dir, history) in runs.items():
        text += changes_table(name, run_dir, history)
    text += ("\n## Repeated evaluations of the same tutor\n\nThe same tutor on the same "
             "problems, rerun at each step while it stayed the current tutor: on the 30 optimization "
             "problems, and on the validation problems in runs that rerun the current tutor.\n\n")
    text += repeats_table(runs)
    text += "\n## Tokens and dollars per agent\n\nOver every evaluation of the run, baseline included.\n\n"
    text += costs_table(runs)
    for name, (run_dir, history) in runs.items():
        if (run_dir / "prompts" / "v0.py").exists():
            text += (f"\n## Code tutors: {name}\n\nMeasured in each tutor's val conversations; "
                     "a message stored without hidden calls made one call.\n\n"
                     + code_table(run_dir, history))
    out = config.RUNS_DIR / args.out
    out.mkdir(parents=True, exist_ok=True)
    if (out / "heldout_original_prompt.jsonl").exists():
        text += ("\n## Held-out: each tutor against the original prompt\n\nEvaluation judge, usual "
                 "student, one conversation per problem; the interval is over problems, paired.\n\n")
        text += heldout_table(out)
    (out / "analysis.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
