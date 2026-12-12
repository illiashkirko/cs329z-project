"""Improvement agent, shared by every mode (src/prompt_only.py, src/constrained.py,
src/code_level.py, src/combined.py): build Claude's view of the opt results, and call Claude."""

from pathlib import Path

from src import config, llm
from src.conversation import format_transcript
from src.data import load_split
from src.evaluate import metrics


def feedback(opt_records: list, transcript=format_transcript) -> dict:
    """Fields for an improver prompt: max_turns, metrics (summary of the opt results) and
    transcripts (all opt transcripts, lowest score first, with scores and judge comments; a
    record without a "comment" key is shown without one). `transcript` formats one
    conversation's messages."""
    m = metrics(opt_records)
    metrics_text = "\n".join([f"- conversations: {len(opt_records)}",
                              f"- mean overall score: {m['overall']:.2f}",
                              *(f"- mean {d}: {m[d]:.2f}" for d in config.RUBRIC_DIMS),
                              f"- student success rate: {m['success_rate']:.0%}",
                              f"- mean tutor turns: {m['mean_turns']:.1f}"])
    scenarios = {s["id"]: s for s in load_split("opt")}
    blocks = []
    for k, r in enumerate(sorted(opt_records, key=lambda r: r["overall"] or 0), 1):
        scn = scenarios[r["scenario_id"]]
        if r["scores"]:
            scores = f"{r['overall']:.2f} (" + ", ".join(
                f"{d} {r['scores'][d]}" for d in config.RUBRIC_DIMS) + ")"
        else:
            scores = "n/a (judge failed)"
        blocks.append(
            f"### Transcript {k}\n"
            f"Problem: {scn['problem']}\n"
            f"Student misconception: {scn['misconception']}\n"
            f"Overall: {scores} | student success: {'yes' if r['success'] else 'no'}"
            f" | tutor turns: {r['n_turns']}\n"
            + (f"Judge comment: {r['comment']}\n" if "comment" in r else "")
            + (f"The tutor's code crashed, which ended the conversation: {r['error']}\n"
               if r.get("error") else "")
            + f"\n{transcript(r['messages'])}")
    return dict(max_turns=config.MAX_TURNS, metrics=metrics_text,
                transcripts="\n\n---\n\n".join(blocks))


def score_text(m: dict) -> str:
    """One line of optimization-split metrics, for the list of Claude's earlier proposals."""
    return (f"overall {m['overall']:.2f} ("
            + ", ".join(f"{d} {m[d]:.2f}" for d in config.RUBRIC_DIMS)
            + f"), student success {m['success_rate']:.0%}")


def ask(prompt: str, out_path: Path):
    """Send `prompt` to Claude and save the reply to `out_path`. Returns (reply, usage).
    If `out_path` already exists it's reused (this is how runs resume), and usage is {}."""
    usage = {}
    if out_path.exists():
        print(f"[skip] {out_path} exists, reusing it")
        return out_path.read_text(), usage
    text = llm.chat(config.IMPROVER_MODEL, [{"role": "user", "content": prompt}],
                    config.IMPROVER_TEMPERATURE, usage=usage)
    out_path.write_text(text)
    return text, usage
