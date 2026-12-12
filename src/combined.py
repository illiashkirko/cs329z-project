"""Combined mode (EM-style): free steps (E-steps: prompt-only rewrites of the whole prompt)
alternate with settings steps (M-steps): COMBINED_FREE_STEPS free steps, then one settings step,
repeated; with 1 free step, E M E M ... For a settings step, Claude first designs settings from
the rewrite just before it: a template made from the current prompt, with a few settings whose
"keep" values give back the current prompt exactly (checked here). Then, as in constrained mode,
Claude picks one value per setting.

The first free steps do exactly what a prompt-only run's first steps do, so a new combined run
can copy them from a prompt-only run with the same setup, then run the rest:
    python -m src.combined --from r5_prompt_only --run-id r5_combined
    python -m src.loop --run-id r5_combined --mode combined

A settings step saves its design (design_iter{i}.json, from Claude's reply in
design_call_iter{i}.txt), prompts/v{i}.json and prompts/v{i}.txt; a design call whose reply is
invalid gets one retry (..._retry.txt), and if that fails too the step is wasted.
Prompts: prompts/combined/design_em.txt; the settings steps use prompts/constrained/improver.txt.
"""

import argparse
import json
import re
import shutil
from collections import Counter
from pathlib import Path

from src import config, constrained, improver, prompt_only

NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def initial(run_dir: Path) -> str:
    """The original prompt, as in prompt-only mode."""
    return prompt_only.initial(run_dir)


def to_prompt(tutor) -> str:
    """A tutor is a prompt (from a free step) or {"settings", "prompt"} (from a settings step)."""
    return tutor if isinstance(tutor, str) else tutor["prompt"]


def normalize(text: str) -> str:
    """Prompt text with runs of spaces collapsed and each line stripped (empty slots leave no
    gaps); line breaks are kept."""
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.strip().splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def render(settings: dict, design: dict) -> str:
    """The tutor's prompt: the template with each setting's chosen text in its slot."""
    text = design["template"]
    for name, value in settings.items():
        text = text.replace("{" + name + "}", design["settings"][name]["values"][value])
    return normalize(text)


def keep_all(design: dict) -> dict:
    """Every setting of a design at "keep": gives back the prompt the design was made from."""
    return {name: "keep" for name in design["settings"]}


def check_design(design, current_prompt: str):
    """What is wrong with a design, or None if it's valid."""
    if not isinstance(design, dict) or not isinstance(design.get("template"), str) \
            or not isinstance(design.get("settings"), dict):
        return 'it must be an object with a "template" string and a "settings" object'
    settings = design["settings"]
    if not 3 <= len(settings) <= 6:
        return f"it has {len(settings)} settings, but must have 3 to 6"
    for name, s in settings.items():
        values = s.get("values") if isinstance(s, dict) else None
        if not NAME.match(name):
            return f'setting name "{name}" must use only lowercase letters, digits and underscores'
        if not isinstance(values, dict) or "keep" not in values or not 2 <= len(values) <= 4:
            return f'setting "{name}" must have "values" with "keep" and 1 to 3 other values'
        for value, text in values.items():
            if not NAME.match(value) or not isinstance(text, str) or "{" in text or "}" in text:
                return (f'setting "{name}", value "{value}": names use lowercase letters, digits '
                        "and underscores, and texts are strings without curly braces")
    slots = Counter(re.findall(r"\{([^{}]*)\}", design["template"]))
    if set(slots) != set(settings) or any(n != 1 for n in slots.values()):
        return (f"the template's slots {sorted(slots)} must be exactly the settings "
                f"{sorted(settings)}, each once")
    if render(keep_all(design), design) != normalize(current_prompt):
        return ('with every setting at "keep", the template gives\n'
                f"{render(keep_all(design), design)}which is not the current prompt")
    return None


def free_steps(run_dir: Path) -> int:
    """Free steps per settings step of a run: from its setup.json, or the current setting."""
    path = run_dir / "setup.json"
    setup = json.loads(path.read_text()) if path.exists() else {}
    return setup.get("free_steps", config.COMBINED_FREE_STEPS)


def analysis_of(run_dir: Path, version: str) -> str:
    """Claude's <analysis> from the step that proposed `version` (v{k})."""
    reply = (run_dir / f"improver_iter{version[1:]}.txt").read_text()
    analysis = re.search(r"<analysis>(.*?)</analysis>", reply, re.DOTALL)
    return analysis.group(1).strip() if analysis else "(none)"


def ask_design(prompt: str, current_prompt: str, out_paths: list):
    """Ask Claude for a design, with one retry that says what was wrong.
    Returns (design or None, error, usage)."""
    usage, note = {}, ""
    for out_path in out_paths:
        text, call_usage = improver.ask(prompt + note, out_path)
        for key, value in call_usage.items():
            usage[key] = usage.get(key, 0) + value
        match = re.search(r"<design>(.*?)</design>", text, re.DOTALL)
        try:
            design = json.loads(match.group(1)) if match else None
        except json.JSONDecodeError:
            design = None
        error = check_design(design, current_prompt) if design is not None else \
            "there is no valid JSON object inside <design>...</design>"
        if not error:
            return design, None, usage
        note = f"\n\nYour previous reply was invalid: {error}. Reply again in the required format."
    return None, f"{out_path}: {error}", usage


def design_cycle(current_prompt: str, opt_records: list, run_dir: Path, i: int, before: dict,
                 rewrites: list):
    """Claude designs step i's settings from the free rewrites just before it
    (`rewrites`: past entries), on top of the current prompt; `before` is the entry of the tutor
    that was current before them. Saved to design_iter{i}.json. Returns (design or None if both
    replies were invalid, usage)."""
    path = run_dir / f"design_iter{i}.json"
    if path.exists():
        return json.loads(path.read_text()), {}
    versions = []
    for p in rewrites:
        status = "kept: it is the current prompt" if p["accepted"] else "not kept"
        text = f"<past_prompt>\n{to_prompt(p['tutor']).strip()}\n</past_prompt>"
        versions.append(f"### {p['version']}: your free rewrite ({status}; optimization score "
                        f"{improver.score_text(p['opt'])})\nYour analysis then:\n"
                        f"{analysis_of(run_dir, p['version'])}"
                        + ("" if p["accepted"] else "\n" + text))
    if any(p["accepted"] for p in rewrites):  # the other prompt is the one the rewrite replaced
        score = f"; optimization score {improver.score_text(before['opt'])}" if before["opt"] else ""
        versions.append(f"### {before['version']}: the prompt your rewrite replaced{score}\n"
                        f"<past_prompt>\n{to_prompt(before['tutor']).strip()}\n</past_prompt>")
    prompt = config.fill_prompt("combined/design_em.txt", current_prompt=current_prompt.strip(),
                                versions="\n\n".join(versions), **improver.feedback(opt_records))
    design, error, usage = ask_design(prompt, current_prompt, [
        run_dir / f"design_call_iter{i}.txt", run_dir / f"design_call_iter{i}_retry.txt"])
    if error:
        print(f"iter {i}: no valid design ({error})")
        return None, usage
    path.write_text(json.dumps(design, indent=2) + "\n")
    return design, usage


def pick_settings(design: dict, current_settings: dict, opt_records: list, run_dir: Path, i: int,
                  past_settings: list, usage: dict):
    """A settings step on `design`: Claude picks one value per setting."""
    options = {name: s["values"] for name, s in design["settings"].items()}
    about = {name: s.get("about", "") for name, s in design["settings"].items()}
    settings, call_usage = constrained.propose_settings(
        current_settings, opt_records, run_dir, i, past_settings, options,
        lambda s: render(s, design), about)
    for key, value in call_usage.items():
        usage[key] = usage.get(key, 0) + value
    return {"settings": settings, "prompt": render(settings, design)}, usage


def propose(current, opt_records: list, run_dir: Path, i: int, past: list):
    """The step's candidate: a free rewrite of the current prompt, or (every free + 1 steps) a
    settings step designed from the free rewrites just before it. Returns (tutor, usage); tutor
    is None for a wasted step."""
    free = free_steps(run_dir)
    if i % (free + 1):  # a free step: rewrite the current prompt
        flat = [dict(p, tutor=to_prompt(p["tutor"])) for p in past if p["tutor"] is not None]
        return prompt_only.propose(to_prompt(current), opt_records, run_dir, i, flat)
    before = {"version": "v0", "tutor": initial(run_dir), "opt": None}
    for p in past[:-free]:
        if p["accepted"]:
            before = p
    design, usage = design_cycle(to_prompt(current), opt_records, run_dir, i, before, past[-free:])
    if design is None:
        return None, usage  # a wasted step
    try:
        return pick_settings(design, keep_all(design), opt_records, run_dir, i, [], usage)
    except ValueError as e:  # both settings replies were invalid
        print(f"iter {i}: no valid settings ({e})")
        return None, usage


def copy_free_steps(src: Path, dst: Path, n: int = None) -> None:
    """Start a combined run at `dst` with the first n (default COMBINED_FREE_STEPS) steps of the
    prompt-only run `src`: its evaluations, Claude's replies, prompts and history entries."""
    from src import loop  # loop imports this module
    n = config.COMBINED_FREE_STEPS if n is None else n
    if (dst / "history.json").exists():
        raise SystemExit(f"{dst} already has steps")
    src_setup = loop.run_setup(src)
    if any(src_setup.get(k) != v for k, v in loop.current_setup("prompt_only").items()):
        raise SystemExit(f"{src} wasn't made with the current setup in prompt-only mode")
    history = json.loads((src / "history.json").read_text())
    if len(history) < n + 1:
        raise SystemExit(f"{src} has only {len(history) - 1} steps, {n} needed")
    (dst / "prompts").mkdir(parents=True, exist_ok=True)
    names = ["iter0_val.jsonl"] + [f"prompts/v{k}.txt" for k in range(n + 1)]
    for k in range(1, n + 1):
        names += [f"improver_iter{k}.txt", f"iter{k}_cand_opt.jsonl", f"iter{k}_val_current.jsonl",
                  f"iter{k}_val.jsonl"]
        # optional: a retry, and the current tutor's opt run (only at step 1 with reuse_current_opt)
        names += [name for name in [f"improver_iter{k}_retry.txt", f"iter{k}_opt.jsonl"]
                  if (src / name).exists()]
    for name in names:
        shutil.copy2(src / name, dst / name)
    (dst / "history.json").write_text(json.dumps(history[:n + 1], indent=2))
    setup = dict(loop.current_setup("combined"), free_steps_copied_from=src.name)
    (dst / "setup.json").write_text(json.dumps(setup, indent=2) + "\n")
    print(f"{dst}: copied steps 1-{n} from {src}")


def main():
    """Start a combined run with the free steps of a finished prompt-only run."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--from", dest="src", required=True, help="prompt-only run id in runs/")
    parser.add_argument("--run-id", required=True, help="new combined run id in runs/")
    args = parser.parse_args()
    copy_free_steps(config.RUNS_DIR / args.src, config.RUNS_DIR / args.run_id)


if __name__ == "__main__":
    main()
