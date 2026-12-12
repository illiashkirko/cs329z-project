"""Human check of the LLM judge, run locally (no API calls).

    python -m src.human_eval sample [--problems 10] [--tutors original_prompt r5_code_v4 ...]
    python -m src.human_eval serve [--port 8000] [--blind]   # then open http://localhost:8000
    python -m src.human_eval report

sample: picks held-out conversations of the same problems for each tutor (runs/<final>/
heldout_<tutor>.jsonl), shuffles them and writes runs/human_eval/items.json (what the rater sees:
the problem, answer, misconception, outcome and transcript, as the judge sees them, but not the
tutor's name or the judge's scores) and key.json (which tutor wrote each item, and the judge's
scores; never served). The rubric shown is the judge's own (prompts/<JUDGE_PROMPT>).
serve: a page on localhost only; each rating is saved to runs/human_eval/ratings.json at once.
For reference, the page shows the judge's scores next to the rater's buttons (never the tutor's
name); --blind hides them.
report: human vs judge per dimension (rank correlation, mean difference, share within 1
point), per tutor, and per pair of tutors on the same problem (does the judge order them like
the human?). Writes runs/human_eval/report.md.
"""

import argparse
import json
import random
import re
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import combinations
from pathlib import Path
from statistics import fmean

from src import config
from src.data import fmt_number, load_split, read_jsonl

FOLDER = config.RUNS_DIR / "human_eval"
TUTORS = ["original_prompt", "r5_prompt_only_v5", "r5_code_v4", "r5_combined_v5"]  # 5-step picks
PAGE = Path(__file__).with_name("human_eval.html")


def rubric() -> str:
    """The judge prompt's grading instructions, for the rater."""
    text = (config.PROMPTS_DIR / config.JUDGE_PROMPT).read_text()
    match = re.search(r"## How to grade\n(.*?)\n## Output", text, re.DOTALL)
    return (match.group(1) if match else text).strip()


def sample(final: Path, tutors: list, problems: int, folder: Path, seed: int = 0) -> int:
    """Write items.json and key.json for `problems` held-out problems x `tutors`."""
    if (folder / "items.json").exists():
        raise SystemExit(f"{folder} already has items; move it away to sample again")
    if problems < 1:
        raise SystemExit("--problems must be at least 1")
    missing = [t for t in tutors if not (final / f"heldout_{t}.jsonl").exists()]
    if missing:
        raise SystemExit(f"No held-out results in {final} for: {', '.join(missing)}")
    records = {t: {r["scenario_id"]: r for r in read_jsonl(final / f"heldout_{t}.jsonl")}
               for t in tutors}
    shared = sorted(set.intersection(*[{i for i, r in rs.items() if r["scores"]}
                                       for rs in records.values()]))
    rng = random.Random(seed)
    chosen = rng.sample(shared, min(problems, len(shared)))
    scenarios = {s["id"]: s for s in load_split("heldout")}
    pairs = [(t, i) for i in chosen for t in tutors]
    rng.shuffle(pairs)
    items, key = [], {}
    for n, (tutor, sid) in enumerate(pairs, 1):
        r, scn = records[tutor][sid], scenarios[sid]
        items.append({"id": f"item{n}", "problem": scn["problem"],
                      "answer": fmt_number(scn["answer"]), "misconception": scn["misconception"],
                      "outcome": (f"Solved after {r['n_turns']} tutor turns" if r["success"]
                                  else f"Not solved within {config.MAX_TURNS} tutor turns"),
                      "messages": [{"role": m["role"], "content": m["content"]} for m in r["messages"]]})
        key[f"item{n}"] = {"tutor": tutor, "scenario_id": sid, "judge": r["scores"]}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "items.json").write_text(json.dumps(
        {"rubric": rubric(), "dims": config.RUBRIC_DIMS, "items": items}, indent=1))
    (folder / "key.json").write_text(json.dumps(key, indent=1))
    return len(items)


def save_rating(folder: Path, rating: dict) -> int:
    """Validate one rating and store it in ratings.json (replacing an earlier one of that item).
    Returns how many items are rated."""
    ids = {item["id"] for item in json.loads((folder / "items.json").read_text())["items"]}
    if rating.get("id") not in ids:
        raise ValueError("unknown item")
    scores = rating.get("scores", {})
    if set(scores) != set(config.RUBRIC_DIMS) or any(s not in range(1, 6) for s in scores.values()):
        raise ValueError("every dimension needs a score from 1 to 5")
    path = folder / "ratings.json"
    ratings = json.loads(path.read_text()) if path.exists() else {}
    ratings[rating["id"]] = {"scores": scores, "comment": str(rating.get("comment", ""))}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(ratings, indent=1))
    tmp.rename(path)
    return len(ratings)


def judge_scores(folder: Path) -> dict:
    """{item: the judge's scores}: all the page may show of key.json (never the tutor)."""
    return {i: k["judge"] for i, k in json.loads((folder / "key.json").read_text()).items()}


class Handler(BaseHTTPRequestHandler):
    """The rating page's local server: serves the page, items.json and ratings.json, and saves
    ratings posted to /rate. key.json is never served: with show_judge, /judge.json gives the
    judge's scores from it, never the tutor."""

    def __init__(self, *args, folder: Path, show_judge: bool = True, **kwargs):
        self.folder = folder
        self.show_judge = show_judge
        super().__init__(*args, **kwargs)

    def send(self, code: int, body: bytes, kind: str = "application/json"):
        """Send a complete response."""
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        """The page, the items, the saved ratings or the judge's scores; anything else is 404."""
        ratings = self.folder / "ratings.json"
        if self.path in ("/", "/index.html"):
            self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/items.json":
            self.send(200, (self.folder / "items.json").read_bytes())
        elif self.path == "/ratings.json":
            self.send(200, ratings.read_bytes() if ratings.exists() else b"{}")
        elif self.path == "/judge.json":
            shown = judge_scores(self.folder) if self.show_judge else {}
            self.send(200, json.dumps({"enabled": self.show_judge, "scores": shown}).encode())
        else:  # key.json is never served
            self.send(404, b'{"error": "not found"}')

    def do_POST(self):
        """Save one rating (POST /rate); an invalid one gets 400 with the reason."""
        if self.path != "/rate":
            return self.send(404, b'{"error": "not found"}')
        try:
            rating = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send(200, json.dumps({"rated": save_rating(self.folder, rating)}).encode())
        except (ValueError, KeyError, TypeError) as e:
            self.send(400, json.dumps({"error": str(e)}).encode())

    def log_message(self, *args):
        """Keep the terminal quiet (no line per request)."""


def spearman(x: list, y: list) -> float:
    """Rank correlation, ties given their average rank."""
    def ranks(v):
        """Rank of each value (0-based), ties sharing their average rank."""
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(v):
            j = i
            while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2
            i = j + 1
        return r
    rx, ry = ranks(x), ranks(y)
    mx, my = fmean(rx), fmean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    var = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return cov / var if var else float("nan")


def report(folder: Path) -> str:
    """Compare the human ratings with the judge's scores and write report.md."""
    if not (folder / "ratings.json").exists():
        raise SystemExit(f"No ratings in {folder} yet: rate some items first "
                         "(python -m src.human_eval serve)")
    key = json.loads((folder / "key.json").read_text())
    ratings = json.loads((folder / "ratings.json").read_text())
    if len(ratings) < 2:
        raise SystemExit("Rate at least 2 items before comparing with the judge")
    rows = [(key[i], r["scores"]) for i, r in ratings.items()]

    def overall(scores: dict) -> float:
        """Mean over the rubric dimensions."""
        return fmean(scores[d] for d in config.RUBRIC_DIMS)

    text = (f"# Human vs judge ({len(rows)} of {len(key)} items rated)\n\n"
            "| dimension | rank correlation | human mean | judge mean | within 1 point |\n"
            "|---|---|---|---|---|\n")
    for dim in [*config.RUBRIC_DIMS, "overall"]:
        get = overall if dim == "overall" else (lambda s, d=dim: s[d])
        h, j = [get(s) for _, s in rows], [get(k["judge"]) for k, _ in rows]
        text += (f"| {dim} | {spearman(h, j):.2f} | {fmean(h):.2f} | {fmean(j):.2f} | "
                 f"{fmean(abs(a - b) <= 1 for a, b in zip(h, j)):.0%} |\n")
    text += "\n| tutor | items | human overall | judge overall |\n|---|---|---|---|\n"
    for tutor in sorted({k["tutor"] for k, _ in rows}):
        mine = [(k, s) for k, s in rows if k["tutor"] == tutor]
        text += (f"| {tutor} | {len(mine)} | {fmean(overall(s) for _, s in mine):.2f} | "
                 f"{fmean(overall(k['judge']) for k, _ in mine):.2f} |\n")
    by_problem = {}
    for k, s in rows:
        by_problem.setdefault(k["scenario_id"], []).append((overall(s), overall(k["judge"])))
    agree = ties = total = 0
    for pairs in by_problem.values():
        for (h1, j1), (h2, j2) in combinations(pairs, 2):
            total += 1
            if h1 == h2 or j1 == j2:
                ties += 1
            else:
                agree += (h1 > h2) == (j1 > j2)
    if total - ties:
        text += (f"\nPairs of tutors on the same problem: the judge orders {agree} of "
                 f"{total - ties} the same way as the human ({agree / (total - ties):.0%}); "
                 f"{ties} pairs tied for one of them.\n")
    (folder / "report.md").write_text(text)
    return text


def main():
    """sample, serve or report (see the module docstring)."""
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["sample", "serve", "report"])
    parser.add_argument("--final", default="final_r5", help="held-out folder in runs/")
    parser.add_argument("--tutors", nargs="+", default=TUTORS, help="held-out file stems")
    parser.add_argument("--problems", type=int, default=10)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--blind", action="store_true", help="serve: hide the judge's scores")
    args = parser.parse_args()
    if args.command == "sample":
        n = sample(config.RUNS_DIR / args.final, args.tutors, args.problems, FOLDER)
        print(f"{FOLDER}: {n} conversations to rate")
    elif args.command == "serve":
        if not (FOLDER / "items.json").exists():
            raise SystemExit(f"No items in {FOLDER}: run python -m src.human_eval sample first")
        print(f"Rate at http://localhost:{args.port}  (ratings go to {FOLDER / 'ratings.json'})")
        print("The judge's scores are hidden." if args.blind else
              "The judge's scores are shown next to yours, for reference (--blind hides them).")
        ThreadingHTTPServer(("127.0.0.1", args.port),
                            partial(Handler, folder=FOLDER, show_judge=not args.blind)).serve_forever()
    else:
        print(report(FOLDER))


if __name__ == "__main__":
    main()
