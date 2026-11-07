"""Free demo: replays the two saved example runs through the real improvement loop with every
API call blocked, prints what happened at each step, then writes an interactive viewer
(examples/viewer.html) and opens it in the browser.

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

EXAMPLES_DIR = config.ROOT / "examples"
RUNS = [(EXAMPLES_DIR / "prompt_only", "prompt_only", "Free prompt rewrite"),
        (EXAMPLES_DIR / "constrained", "constrained", "Constrained settings")]
VIEWER_PATH = EXAMPLES_DIR / "viewer.html"
TEMPLATE_PATH = Path(__file__).with_name("viewer_template.html")


def replay(run_dir: Path, mode: str) -> list:
    """Rerun a finished run with loop.run on its saved files (API calls must be blocked by the
    caller) and return its history. The loop's own progress output is hidden."""
    n_steps = len(json.loads((run_dir / "history.json").read_text())) - 1
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return loop.run(run_dir, n_steps, mode)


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
    """A version's tutor: the prompt text (prompt-only) or the settings dict (constrained)."""
    if mode == "constrained":
        return json.loads((run_dir / "prompts" / f"{version}.json").read_text())
    return (run_dir / "prompts" / f"{version}.txt").read_text().strip()


def sentences(text: str) -> list:
    """Split a prompt into sentences, each keeping its trailing whitespace (so joining them
    gives the text back)."""
    return re.findall(r".+?(?:[.!?:](?=\s|$)|\n|$)\s*", text, re.DOTALL)


def change(run_dir: Path, mode: str, parent: str, version: str) -> dict:
    """What a candidate changed from its parent: the settings, or the new prompt split into
    sentences marked kept ("=") or added ("+"), plus the sentences it removed."""
    before, after = tutor(run_dir, mode, parent), tutor(run_dir, mode, version)
    if mode == "constrained":
        options = constrained.load_settings()["options"]
        return {"kind": "settings",
                "rows": [{"name": k, "before": before[k], "after": after[k],
                          "sentence": options[k][after[k]]} for k in after]}
    a, b = sentences(before), sentences(after)
    new, removed = [], []
    matcher = difflib.SequenceMatcher(None, [s.strip() for s in a], [s.strip() for s in b],
                                      autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        new += [["=" if op == "equal" else "+", s] for s in b[j1:j2]]
        if op != "equal":
            removed += [s.strip() for s in a[i1:i2]]
    return {"kind": "prompt", "new": new, "removed": removed,
            "words_before": len(before.split()), "words_after": len(after.split())}


def change_summary(c: dict) -> str:
    if c["kind"] == "settings":
        changed = [f"{r['name']}: {r['before']} -> {r['after']}" for r in c["rows"]
                   if r["before"] != r["after"]]
        return "; ".join(changed)
    added = sum(op == "+" for op, _ in c["new"])
    return (f"rewrote the prompt: {c['words_before']} -> {c['words_after']} words, "
            f"{added} sentences added or reworded, {len(c['removed'])} removed")


def conversation(r: dict) -> dict:
    return {k: r[k] for k in ["messages", "scores", "overall", "comment", "success", "n_turns"]}


def run_data(run_dir: Path, mode: str, title: str, history: list) -> dict:
    """Everything the viewer shows for one run."""
    val0 = metrics(read_jsonl(run_dir / "iter0_val.jsonl"))
    steps = [{"iter": 0, "version": "v0", "accepted": True, "val": history[0]["val"],
              "success": val0["success_rate"], "tutor": tutor(run_dir, mode, "v0")}]
    for h in history[1:]:
        i = h["iter"]
        steps.append({
            "iter": i, "version": h["version"], "parent": h["parent"], "accepted": h["accepted"],
            "val": h["val"], "val_current": h["val_current"], "opt": h["opt"],
            "opt_current": metrics(read_jsonl(run_dir / f"iter{i}_opt.jsonl"))["overall"],
            "success": metrics(read_jsonl(run_dir / f"iter{i}_val.jsonl"))["success_rate"],
            "analysis": analysis(run_dir, i),
            "change": change(run_dir, mode, h["parent"], h["version"])})
    scenarios = {s["id"]: s for s in load_split("val")}
    by_version = {s["version"]: {r["scenario_id"]: conversation(r)
                                 for r in read_jsonl(run_dir / f"iter{s['iter']}_val.jsonl")}
                  for s in steps}
    problems = [{"id": sid, "problem": scn["problem"], "answer": fmt_number(scn["answer"]),
                 "wrong_answer": fmt_number(scn["wrong_answer"]),
                 "misconception": scn["misconception"],
                 "conversations": {v: recs[sid] for v, recs in by_version.items() if sid in recs}}
                for sid, scn in scenarios.items() if sid in by_version["v0"]]
    best = next(s["version"] for s in reversed(steps) if s["accepted"])
    return {"title": title, "mode": mode, "steps": steps, "best": best, "problems": problems}


def narrate(data: dict) -> None:
    print(f"\n=== {data['title']} ===")
    s0 = data["steps"][0]
    print(f"Start: tutor v0 scores {s0['val']:.2f} on the 30 validation problems "
          f"(student success {s0['success']:.0%}).")
    for s in data["steps"][1:]:
        first = headline(s["analysis"])
        verdict = "KEPT" if s["accepted"] else "rejected"
        print(f"\nStep {s['iter']}: the current tutor ({s['parent']}) scores {s['opt_current']:.2f} "
              f"on the 30 optimization problems.")
        print(f"  Claude's diagnosis: \"{first[:220]}{'...' if len(first) > 220 else ''}\"")
        print(f"  Claude's change:    {change_summary(s['change'])}")
        print(f"  Candidate {s['version']} on validation: {s['val']:.2f} vs current "
              f"{s['val_current']:.2f}, success {s['success']:.0%} -> {verdict}")
    best = next(s for s in data["steps"] if s["version"] == data["best"])
    print(f"\nBest tutor: {best['version']} ({best['val']:.2f}, success {best['success']:.0%}).")


def write_viewer(runs: list, out_path: Path) -> None:
    payload = json.dumps(runs).replace("</", "<\\/")  # safe inside <script>
    out_path.write_text(TEMPLATE_PATH.read_text().replace("__DATA__", payload))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-open", action="store_true", help="don't open the viewer")
    args = parser.parse_args()

    llm.block_calls()
    print("Replaying two saved runs through the improvement loop. API calls are blocked,")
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
