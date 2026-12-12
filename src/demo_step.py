"""One step of the code loop as four plain, terminal-style slides (everything is shown at
once). All of it comes from the saved run runs/r5_code (step
2, the first change the run kept); no API calls are made:
1. the current tutor (the original prompt) on one validation problem, and the judge's score;
2. the one call to Claude: what it is given, and its reply (an analysis, then the new code);
3. the code Claude wrote;
4. the new tutor on the same problem (same student seed), and the validation average that kept it.
The problem shown is the one whose score rose the most of the 60.

Usage: python -m src.demo_step [--no-open]
Writes runs/demo_step.html. Right arrow, space or a click: next slide; left arrow: back;
1-4: jump to a slide; f: full screen.
"""

import argparse
import json
import re
import webbrowser
from pathlib import Path

from src import config
from src.data import fmt_number, load_split, read_jsonl
from src.evaluate import metrics

RUN = config.RUNS_DIR / "r5_code"
STEP = 2
PROBLEM = "5000864"
OUT = config.RUNS_DIR / "demo_step.html"
TEMPLATE = Path(__file__).with_name("demo_step_template.html")
MAX_EXCERPT_CHARS = 72  # longer code lines are cut in the excerpts

# Excerpts of the conversations: message index -> the parts of it shown.
BEFORE_SHOWN = {0: ["Final answer: 17"], 14: ["Final answer: 35"],
                15: ["Your logic is sound, and your final answer is correct!"]}
AFTER_SHOWN = {0: ["Final answer: 17"],
               3: ["Can you tell me how many watermelons Carl sold in total, based on the fact "
                   "that he made $105 in profit for the day?"],
               4: ["That gives 105 / $3 = 35 watermelons sold."],
               6: ["So 35 + 18 = 53 watermelons.", "Final answer: 53"]}
BEFORE_COMMENT = "ultimately affirmed an incorrect final answer"
AFTER_COMMENT = "they clearly identified the specific error"
MAX_DESIGN_CHARS = 76  # longer lines of Claude's design list are cut
# Parts of the new code: (what it does, line ranges they span, lines in the excerpt)
PARTS = [("check the answer in code", [(73, 76), (105, 108)], [74, 108]),
         ("diagnose the first wrong step", [(78, 89)], [79, 82]),
         ("hints escalate each turn", [(91, 103)], [94, 102])]


def require(text: str, phrase: str, where: str) -> None:
    """Stop if a quoted phrase is not in its source, so the page only quotes what the run says."""
    if phrase not in text:
        raise SystemExit(f"{where} no longer contains: {phrase!r}")


def conversation(record: dict, shown: dict, comment: str) -> dict:
    """The excerpts of a conversation the page shows, with its judge result."""
    messages, skipped = [], 0
    for i, m in enumerate(record["messages"]):
        if i not in shown:
            skipped += 1
            continue
        for part in shown[i]:
            require(m["content"], part, f"message {i} of conversation {record['scenario_id']}")
        messages.append({"role": m["role"], "skipped_before": skipped, "parts": shown[i],
                         "starts": m["content"].startswith(shown[i][0])})
        skipped = 0
    require(record["comment"], comment, f"the judge's comment on {record['scenario_id']}")
    return {"messages": messages, "skipped_after": skipped, "overall": record["overall"],
            "comment": comment, "success": record["success"], "turns": record["n_turns"]}


def excerpt(lines: list, numbers: list) -> list:
    """[line number, text] for the given lines (1-based), without indentation and cut to
    MAX_EXCERPT_CHARS."""
    out = []
    for n in numbers:
        s = lines[n - 1].strip()
        out.append([n, s if len(s) <= MAX_EXCERPT_CHARS else s[:MAX_EXCERPT_CHARS - 1].rstrip() + "…"])
    return out


def analysis_lists(reply: str) -> tuple:
    """(failure patterns, design items) of a code-mode reply's <analysis>: the bold headings of its
    numbered list, and the first sentence of each top-level "- " item after "New design"."""
    analysis = reply.split("<analysis>")[1].split("</analysis>")[0]
    patterns = re.findall(r"^\d+\. \*\*(.+?)\*\*", analysis, re.MULTILINE)
    design = []
    for line in analysis.split("New design")[1].splitlines():
        if line.startswith("- "):
            s = re.split(r"(?<=[.:])\s", line[2:].strip())[0].rstrip(":")
            design.append(s if len(s) <= MAX_DESIGN_CHARS else s[:MAX_DESIGN_CHARS - 1].rstrip() + "…")
    if not patterns or not design:
        raise SystemExit("the reply's <analysis> has no numbered failure patterns or no design list")
    return patterns, design


def build() -> dict:
    """The page's data, read from the saved run."""
    history = json.loads((RUN / "history.json").read_text())
    setup = json.loads((RUN / "setup.json").read_text())
    h = history[STEP]
    if not h["accepted"]:
        raise SystemExit(f"step {STEP} of {RUN.name} was not kept")
    scenario = next(s for s in load_split(setup["val_split"]) if s["id"] == PROBLEM)

    def record(name):
        return next(r for r in read_jsonl(RUN / name) if r["scenario_id"] == PROBLEM)

    patterns, design = analysis_lists((RUN / f"improver_iter{STEP}.txt").read_text())

    old_code = (RUN / "prompts" / f"{h['parent']}.py").read_text().rstrip("\n").split("\n")
    new_code = (RUN / "prompts" / f"{h['version']}.py").read_text().rstrip("\n").split("\n")
    val_new = read_jsonl(RUN / f"iter{STEP}_val.jsonl")
    current, new = metrics(read_jsonl(RUN / f"iter{STEP}_val_current.jsonl")), metrics(val_new)
    return {
        "step": STEP, "problem": scenario["problem"], "answer": fmt_number(scenario["answer"]),
        "before": conversation(record(f"iter{STEP}_val_current.jsonl"), BEFORE_SHOWN, BEFORE_COMMENT),
        "after": conversation(record(f"iter{STEP}_val.jsonl"), AFTER_SHOWN, AFTER_COMMENT),
        "n_opt": len(read_jsonl(RUN / h["current_opt"])), "n_val": len(val_new),
        "old_lines": len(old_code), "new_lines": len(new_code),
        "patterns": patterns, "design": design,
        "past": [{"step": p["iter"], "kept": p["accepted"]} for p in history[1:STEP]],
        "parts": [{"title": t, "ranges": r, "excerpt": excerpt(new_code, n)} for t, r, n in PARTS],
        "val": {"current": current["overall"], "new": new["overall"],
                "current_success": current["success_rate"], "new_success": new["success_rate"]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--no-open", action="store_true", help="don't open the page")
    args = parser.parse_args()
    data = json.dumps(build(), ensure_ascii=False).replace("</", "<\\/")
    OUT.write_text(TEMPLATE.read_text().replace("__DATA__", data))
    print(f"wrote {OUT}")
    if not args.no_open:
        webbrowser.open(OUT.as_uri())


if __name__ == "__main__":
    main()
