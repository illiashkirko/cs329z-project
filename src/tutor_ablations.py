"""Tutor ablations (an analysis of what two found tutors rely on, not of the optimizer; for
optimizer ablations see loop.ABLATIONS): remove one component of a round-5 tutor at a time and
rerun the 50 held-out problems with the same student, judge and seed as runs/final_r5.

code v4 (code's 5-step pick), one change to its file per variant:
  no_diagnosis        no first-turn diagnosis call (nor the computer facts added to it)
  no_hint_levels      the hint level stays 0 (no escalation over the turns)
  no_status           no per-turn status block (wrong answer, repeats, pushback, arithmetic
                      errors in the student's message)
  no_output_check     the first draft is sent as is (no leak, length or arithmetic check, no redraft)
  no_computer_checks  the arithmetic, skipped-step and unsupported-number checks find nothing
  prompt_only         v4's PROMPT, word for word, run as an ordinary prompt (one call per turn,
                      no code)
combined v2 (combined's best, its first settings step): each of its 5 settings set back to "keep".
(v4's check of a correct final answer is not ablated: the conversation ends before it can run.)

    python -m src.tutor_ablations --dry-run   # build and check the variants, no API calls
    python -m src.tutor_ablations             # run them (about $0.26 each); reruns reuse finished files
                                              # (no API calls or key needed once all exist)
Writes runs/final_r5/tutor_ablations/: the variants, their held-out records and
tutor_ablations.md (each
variant minus the full tutor, paired by problem).
"""

import argparse
import json
from statistics import fmean

from src import code_level, combined, config, llm
from src.analysis import paired
from src.data import load_split, read_jsonl
from src.evaluate import evaluate

FINAL = config.RUNS_DIR / "final_r5"
OUT = FINAL / "tutor_ablations"
CODE_RUN, CODE_VERSION = config.RUNS_DIR / "r5_code", "v4"
COMBINED_RUN, COMBINED_ITER = config.RUNS_DIR / "r5_combined", 2

# (variant, what is removed, [(text in v4.py, replacement)]); each text must occur exactly once
CODE_EDITS = [
    ("no_diagnosis", "first-turn diagnosis call",
     [('        if "diag" not in state:\n', "        if False:  # ablation: no diagnosis call\n")]),
    ("no_hint_levels", "escalating hints",
     [("        lvl = max(turn - 1, repeats - 1, 0)\n", "        lvl = 0  # ablation: no escalation\n")]),
    ("no_status", "per-turn status block",
     [('f"## Status\\n{status}\\n\\n## {hint}")', 'f"## {hint}")  # ablation: no status')]),
    ("no_output_check", "output check and redraft",
     [("        if _bad(out, answer, stext) or len(out.split()) > 130 or issues:\n",
       "        if False:  # ablation: no output check\n")]),
    ("no_computer_checks", "computer checks (arithmetic, skipped step, unsupported numbers)",
     [("\n\ndef reply(", "\n\ndef _arith(text):  # ablation: no computer checks\n    return []\n\n\n"
       "def _skipped(solution, known):\n    return []\n\n\n"
       "def _unsupported(out, allowed_text):\n    return []\n\n\ndef reply(")]),
]
# the message v4's reply() returns when its own code raises, which would hide a broken variant
V4_FALLBACK = ("Let's look at your first step again. What does the problem tell us there, and how "
               "did you use it?")


def edit(code: str, changes: list) -> str:
    """Apply (old text, new text) replacements to a tutor file; each old text must occur exactly
    once, so an edit can't silently miss or hit the wrong place."""
    for old, new in changes:
        if code.count(old) != 1:
            raise ValueError(f"expected exactly one {old!r} in the tutor file")
        code = code.replace(old, new)
    return code


def prompt_of(code: str) -> str:
    """The PROMPT string a code tutor defines (run in the same restricted namespace as the loop)."""
    namespace = code_level._namespace()
    exec(compile(code, "tutor.py", "exec"), namespace)
    return namespace["PROMPT"]


def code_variants(code: str) -> list:
    """[(name, what is removed, tutor)]: a .py text for code variants, a prompt for prompt_only."""
    return ([(name, about, edit(code, changes)) for name, about, changes in CODE_EDITS]
            + [("prompt_only", "all code (PROMPT as an ordinary prompt)", prompt_of(code))])


def combined_variants(design: dict, choice: dict) -> list:
    """[(name, what is removed, prompt)]: the chosen settings with one set back to "keep"."""
    return [(f"keep_{name}", f"setting {name} ({choice[name]})",
             combined.render({**choice, name: "keep"}, design))
            for name in design["settings"] if choice[name] != "keep"]


def smoke(code: str, scn: dict) -> list:
    """Run 3 turns with a fake model; returns the number of model calls per turn. Raises if the
    file breaks, including bugs that v4's own try/except would turn into its fallback message."""
    messages = [{"role": "student", "content": f"{scn['incorrect_solution']}\nFinal answer: 1"}]
    state, calls = {}, []
    for _ in range(3):
        message, outputs = code_level.run_reply(
            code, scn, messages, state, lambda system, chat: "Which step did you do first?")
        if message == V4_FALLBACK:
            raise ValueError("the tutor's code raised and fell back")
        calls.append(len(outputs))
        messages += [{"role": "tutor", "content": message},
                     {"role": "student", "content": "I still think it's right.\nFinal answer: 1"}]
    return calls


def build() -> dict:
    """{tutor: [(name, what is removed, tutor text)]}, with the full tutor first; checks each."""
    needed = [CODE_RUN / "prompts" / f"{CODE_VERSION}.py",
              COMBINED_RUN / f"design_iter{COMBINED_ITER}.json",
              COMBINED_RUN / "prompts" / f"v{COMBINED_ITER}.json"]
    missing = [str(p) for p in needed if not p.exists()]
    if missing:
        raise SystemExit("The ablations need the round-5 runs; missing: " + ", ".join(missing))
    code = (CODE_RUN / "prompts" / f"{CODE_VERSION}.py").read_text()
    design = json.loads((COMBINED_RUN / f"design_iter{COMBINED_ITER}.json").read_text())
    choice = json.loads((COMBINED_RUN / "prompts" / f"v{COMBINED_ITER}.json").read_text())
    full_prompt = (COMBINED_RUN / "prompts" / f"v{COMBINED_ITER}.txt").read_text()
    if combined.render(choice, design) != combined.normalize(full_prompt):
        raise ValueError("the design and choice don't give back the combined tutor")
    scn = load_split("heldout")[0]
    print(f"code {CODE_VERSION}: model calls per turn in 3 fake turns")
    print(f"  full: {smoke(code, scn)}")
    for name, _, text in code_variants(code)[:-1]:
        errors = code_level.check(text)
        if errors:
            raise ValueError(f"{name}: {errors}")
        print(f"  {name}: {smoke(text, scn)}")
    return {f"combined_v{COMBINED_ITER}": [("full", "nothing", full_prompt),
                                          *combined_variants(design, choice)],
            f"code_{CODE_VERSION}": [("full", "nothing", code), *code_variants(code)]}


def report(results: dict) -> str:
    """tutor_ablations.md: per tutor, each variant's held-out score and its change against the full
    tutor and the original prompt (paired by problem, with 95% intervals)."""
    base = read_jsonl(FINAL / "heldout_original_prompt.jsonl")
    text = ("# Held-out tutor ablations (50 problems, 1 seed)\n\nEach variant removes one component. "
            "Δ is paired by problem, with its 95% interval; success is the share of problems the "
            "student solved.\n")
    for tutor, rows in results.items():
        full = rows[0][2]
        text += (f"\n## {tutor}\n\n| variant | removed | overall | Δ vs full [95%] | "
                 "Δ vs original prompt [95%] | success |\n|---|---|---|---|---|---|\n")
        for name, about, records in rows:
            scored = [r for r in records if r["scores"]]
            d_full = "" if name == "full" else "{:+.2f} [{:+.2f}, {:+.2f}]".format(
                *(lambda m, h, n: (m, m - h, m + h))(*paired(records, full)))
            m, h, _ = paired(records, base)
            text += (f"| {name} | {about} | {fmean(r['overall'] for r in scored):.2f} | {d_full} | "
                     f"{m:+.2f} [{m - h:+.2f}, {m + h:+.2f}] | "
                     f"{fmean(r['success'] for r in records):.0%} |\n")
    return text


def main():
    """Build and check the variants, then (unless --dry-run) run them on held-out and report."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="build and check, no API calls")
    args = parser.parse_args()
    variants = build()
    OUT.mkdir(parents=True, exist_ok=True)
    for tutor, rows in variants.items():
        for name, _, text in rows[1:]:
            suffix = ".py" if text.startswith("import") else ".txt"
            (OUT / f"{tutor}_{name}{suffix}").write_text(text)
    if args.dry_run:
        print(f"{sum(len(r) - 1 for r in variants.values())} variants written to {OUT}")
        return
    # the full tutors' records are the ones in runs/final_r5 (same split, student, judge, seed)
    full_files = {f"code_{CODE_VERSION}": FINAL / f"heldout_r5_code_{CODE_VERSION}.jsonl",
                  f"combined_v{COMBINED_ITER}": FINAL / f"heldout_r5_combined_v{COMBINED_ITER}.jsonl"}
    missing = [str(p) for p in [*full_files.values(), FINAL / "heldout_original_prompt.jsonl"]
               if not p.exists()]
    if missing:
        raise SystemExit("Run the held-out evaluation first (python -m src.heldout ... --out "
                         "final_r5 --all-current); missing: " + ", ".join(missing))
    llm.prepare_calls([OUT / f"heldout_{tutor}_{name}.jsonl"
                       for tutor, rows in variants.items() for name, _, _ in rows[1:]])
    results = {}
    for tutor, rows in variants.items():
        results[tutor] = [("full", "nothing", read_jsonl(full_files[tutor]))]
        for name, about, text in rows[1:]:
            tutor_text = code_level.CodeTutor(text) if text.startswith("import") else text
            results[tutor].append((name, about, evaluate(
                tutor_text, "heldout", OUT / f"heldout_{tutor}_{name}.jsonl",
                version=f"{tutor}_{name}", judge_model=config.EVAL_JUDGE_MODEL)))
    text = report(results)
    (OUT / "tutor_ablations.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
