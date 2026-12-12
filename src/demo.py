"""Free demo: replays the paper's three runs (prompt-only, combined and code, 8 steps each, in
runs/prompt_only, runs/combined, runs/code) through the real improvement loop with every API call blocked, prints what happened
at each step, then writes an interactive viewer (runs/viewer.html) and opens it.

Usage: python -m src.demo [--no-open]
"""

import argparse
import contextlib
import difflib
import io
import json
import re
import webbrowser
from pathlib import Path

from src import config, constrained, llm, loop
from src.data import fmt_number, load_split, read_jsonl
from src.evaluate import metrics

RUNS = [(config.RUNS_DIR / "prompt_only", "prompt_only", "Free"),
        (config.RUNS_DIR / "combined", "combined", "EM"),
        (config.RUNS_DIR / "code", "code", "Code")]
VIEWER_PATH = config.RUNS_DIR / "viewer.html"
VIEWER_PROBLEMS = 30  # validation problems the viewer includes, to keep the page small
TEMPLATE_PATH = Path(__file__).with_name("viewer_template.html")


def replay(run_dir: Path, mode: str) -> list:
    """Rerun a finished run with loop.run on its saved files, with the setup it was made with
    (API calls must be blocked by the caller), and return its history. The loop's own progress
    output is hidden."""
    if not (run_dir / "history.json").exists():
        raise SystemExit(f"{run_dir} is missing: the demo replays the saved runs runs/prompt_only, runs/combined and runs/code")
    n_steps = len(json.loads((run_dir / "history.json").read_text())) - 1
    setup = loop.run_setup(run_dir)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return loop.run(run_dir, n_steps, mode, setup.get("ablation"), setup["val_split"],
                        setup["rerun_current"], setup.get("reuse_current_opt", False))


def analysis(run_dir: Path, i: int) -> str:
    """Claude's <analysis> for step i (from the retry reply if the first one was invalid)."""
    path = run_dir / f"improver_iter{i}_retry.txt"
    if not path.exists():
        path = run_dir / f"improver_iter{i}.txt"
    text = path.read_text()
    match = re.search(r"<analysis>(.*?)</analysis>", text, re.DOTALL)
    return (match.group(1) if match else text).replace("**", "").strip()


def headline(analysis_text: str) -> str:
    """The first sentence of the first real line (skipping headings and list numbers)."""
    for line in analysis_text.splitlines():
        line = re.sub(r"^\s*(\d+[.)]|[-*•])\s*", "", line).strip()
        if len(line.split()) >= 6:
            return re.split(r"(?<=[.!?])\s", line, maxsplit=1)[0]
    return analysis_text


def tutor(run_dir: Path, mode: str, version: str):
    """A version's tutor: the prompt text (prompt-only), the settings dict (constrained) or
    the Python file (code)."""
    if mode == "constrained":
        return json.loads((run_dir / "prompts" / f"{version}.json").read_text())
    if mode == "code":
        return (run_dir / "prompts" / f"{version}.py").read_text().rstrip()
    return (run_dir / "prompts" / f"{version}.txt").read_text().strip()


def sentences(text: str) -> list:
    """Split a prompt into sentences, each keeping its trailing whitespace (so joining them
    gives the text back)."""
    return re.findall(r".+?(?:[.!?:](?=\s|$)|\n|$)\s*", text, re.DOTALL)


def change(run_dir: Path, mode: str, parent: str, version: str) -> dict:
    """What a candidate changed from its parent: the settings, or the new prompt (code) split
    into sentences (lines) marked kept ("=") or added ("+"), plus the ones it removed."""
    before, after = tutor(run_dir, mode, parent), tutor(run_dir, mode, version)
    if mode == "constrained":
        options = constrained.load_settings()["options"]
        return {"kind": "settings",
                "rows": [{"name": k, "before": before[k], "after": after[k],
                          "sentence": options[k][after[k]]} for k in after]}
    split = (lambda t: t.splitlines(keepends=True)) if mode == "code" else sentences
    a, b = split(before), split(after)
    new, removed = [], []
    matcher = difflib.SequenceMatcher(None, [s.strip() for s in a], [s.strip() for s in b],
                                      autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        new += [["=" if op == "equal" else "+", s] for s in b[j1:j2]]
        if op != "equal":
            removed += [s.strip() for s in a[i1:i2]]
    if mode == "code":
        return {"kind": "code", "new": new, "removed": removed,
                "lines_before": len(a), "lines_after": len(b)}
    return {"kind": "prompt", "new": new, "removed": removed,
            "words_before": len(before.split()), "words_after": len(after.split())}


def change_summary(c: dict) -> str:
    """One line describing a change (see change())."""
    if c["kind"] == "settings":
        changed = [f"{r['name']}: {r['before']} -> {r['after']}" for r in c["rows"]
                   if r["before"] != r["after"]]
        return "; ".join(changed)
    added = sum(op == "+" for op, _ in c["new"])
    if c["kind"] == "code":
        return (f"rewrote the code: {c['lines_before']} -> {c['lines_after']} lines, "
                f"{added} lines added or changed, {len(c['removed'])} removed")
    return (f"rewrote the prompt: {c['words_before']} -> {c['words_after']} words, "
            f"{added} sentences added or reworded, {len(c['removed'])} removed")


def conversation(r: dict) -> dict:
    """The fields of a conversation record that the viewer shows."""
    return {k: r[k] for k in ["messages", "scores", "overall", "comment", "success", "n_turns"]}


def run_data(run_dir: Path, mode: str, title: str, history: list) -> dict:
    """Everything the viewer shows for one run."""
    val_split = loop.run_setup(run_dir)["val_split"]
    val0 = metrics(read_jsonl(run_dir / "iter0_val.jsonl"))
    steps = [{"iter": 0, "version": "v0", "accepted": True, "val": history[0]["val"],
              "success": val0["success_rate"], "tutor": tutor(run_dir, mode, "v0")}]
    for h in history[1:]:
        i = h["iter"]
        if h.get("invalid"):  # a code candidate that failed its checks twice
            steps.append({
                "iter": i, "version": h["version"], "parent": h["parent"], "accepted": False,
                "invalid": True, "val": None, "val_current": h["val_current"],
                "opt_current": metrics(read_jsonl(run_dir / opt_file(h)))["overall"],
                "analysis": analysis(run_dir, i),
                "errors": (run_dir / "prompts" / f"{h['version']}.errors.txt").read_text().strip()})
            continue
        steps.append({
            "iter": i, "version": h["version"], "parent": h["parent"], "accepted": h["accepted"],
            "val": h["val"], "val_current": h["val_current"], "opt": h["opt"],
            "opt_current": metrics(read_jsonl(run_dir / opt_file(h)))["overall"],
            "success": metrics(read_jsonl(run_dir / f"iter{i}_val.jsonl"))["success_rate"],
            "analysis": analysis(run_dir, i),
            "change": change(run_dir, mode, h["parent"], h["version"])})
    scenarios = {s["id"]: s for s in load_split(val_split)[:VIEWER_PROBLEMS]}
    by_version = {s["version"]: {r["scenario_id"]: conversation(r)
                                 for r in read_jsonl(run_dir / f"iter{s['iter']}_val.jsonl")}
                  for s in steps if not s.get("invalid")}
    problems = [{"id": sid, "problem": scn["problem"], "answer": fmt_number(scn["answer"]),
                 "wrong_answer": fmt_number(scn["wrong_answer"]),
                 "misconception": scn["misconception"],
                 "conversations": {v: recs[sid] for v, recs in by_version.items() if sid in recs}}
                for sid, scn in scenarios.items() if sid in by_version["v0"]]
    best = next(s["version"] for s in reversed(steps) if s["accepted"])
    return {"title": title, "mode": mode, "steps": steps, "best": best, "problems": problems,
            "n_val": len(read_jsonl(run_dir / "iter0_val.jsonl"))}


def opt_file(h: dict) -> str:
    """The file with the current tutor's optimization-set results at a step: its own run, or
    (in runs that reuse them) the step that last ran that tutor."""
    return h.get("current_opt", f"iter{h['iter']}_opt.jsonl")


def narrate(data: dict) -> None:
    """Print what happened at each step of one replayed run."""
    print(f"\n=== {data['title']} ===")
    s0 = data["steps"][0]
    print(f"Start: tutor v0 scores {s0['val']:.2f} on the {data['n_val']} validation problems "
          f"(student success {s0['success']:.0%}).")
    for s in data["steps"][1:]:
        first = headline(s["analysis"])
        if s.get("invalid"):
            print(f"\nStep {s['iter']}: Claude's code failed the automated checks twice "
                  f"(wasted step): {s['errors'].splitlines()[0]}")
            continue
        verdict = "KEPT" if s["accepted"] else "rejected"
        print(f"\nStep {s['iter']}: the current tutor ({s['parent']}) scores {s['opt_current']:.2f} "
              f"on the optimization problems.")
        print(f"  Claude's diagnosis: \"{first[:220]}{'...' if len(first) > 220 else ''}\"")
        print(f"  Claude's change:    {change_summary(s['change'])}")
        print(f"  Candidate {s['version']} on validation: {s['val']:.2f} vs current "
              f"{s['val_current']:.2f}, success {s['success']:.0%} -> {verdict}")
    best = next(s for s in data["steps"] if s["version"] == data["best"])
    print(f"\nBest tutor: {best['version']} ({best['val']:.2f}, success {best['success']:.0%}).")


def write_viewer(runs: list, out_path: Path) -> None:
    """Write the viewer page with the runs' data embedded."""
    payload = json.dumps(runs).replace("</", "<\\/")  # safe inside <script>
    out_path.write_text(TEMPLATE_PATH.read_text().replace("__DATA__", payload))


def main():
    """Replay the runs, narrate them and write (and open) the viewer."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-open", action="store_true", help="don't open the viewer")
    args = parser.parse_args()

    llm.block_calls()
    print(f"Replaying {len(RUNS)} saved runs through the improvement loop. API calls are blocked,")
    print("so every conversation, judge score and Claude reply comes from the saved files.")
    runs = []
    for run_dir, mode, title in RUNS:
        data = run_data(run_dir, mode, title, replay(run_dir, mode))
        narrate(data)
        runs.append(data)
    write_viewer(runs, VIEWER_PATH)
    print(f"\nNo API calls were made. Interactive viewer: {VIEWER_PATH}")
    if not args.no_open:
        webbrowser.open(VIEWER_PATH.as_uri())


if __name__ == "__main__":
    main()
