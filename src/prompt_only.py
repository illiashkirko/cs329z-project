"""Prompt-only mode: the tutor is a system prompt, and Claude rewrites the whole prompt.
Prompts: prompts/prompt_only/tutor_v0.txt (starting prompt), prompts/prompt_only/improver.txt.
"""

import re
from pathlib import Path

from src import config, improver


def initial(run_dir: Path) -> str:
    """The run's starting prompt, saved as prompts/v0.txt (kept as is when a run resumes)."""
    path = run_dir / "prompts" / "v0.txt"
    if not path.exists():
        path.write_text(config.fill_prompt("prompt_only/tutor_v0.txt"))
    return path.read_text()


def to_prompt(tutor: str) -> str:
    """The tutor's system prompt (here the tutor is the prompt itself)."""
    return tutor


def propose(current: str, opt_records: list, run_dir: Path, i: int, past: list):
    """Ask Claude for a rewritten prompt. `past` lists the earlier candidates in this run
    (shown with their optimization-split scores). Saves Claude's reply to improver_iter{i}.txt and the new prompt
    to prompts/v{i}.txt. Returns (new_prompt, usage)."""
    past_text = "\n\n".join(
        f"{p['version']} ({'kept' if p['accepted'] else 'not kept'}; optimization score "
        f"{improver.score_text(p['opt'])}):\n<past_prompt>\n"
        f"{p['tutor'].strip()}\n</past_prompt>" for p in past) or "None yet."
    prompt = config.fill_prompt("prompt_only/improver.txt", current_prompt=current.strip(),
                                past=past_text, **improver.feedback(opt_records))
    out_path = run_dir / f"improver_iter{i}.txt"
    text, usage = improver.ask(prompt, out_path)
    match = re.search(r"<prompt>(.*?)</prompt>", text, re.DOTALL)
    if not match or not match.group(1).strip():
        raise ValueError(f"{out_path} has no <prompt>...</prompt> block")
    new_prompt = match.group(1).strip()
    (run_dir / "prompts" / f"v{i}.txt").write_text(new_prompt + "\n")
    return new_prompt, usage
