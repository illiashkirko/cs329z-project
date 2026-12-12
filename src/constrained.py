"""Constrained mode: the tutor is a dict of settings, and Claude picks one allowed value per
setting. Each value adds a fixed sentence to a fixed prompt template.
Prompts: prompts/constrained/settings.json (allowed values, their sentences and the
defaults), prompts/constrained/tutor_template.txt, prompts/constrained/improver.txt.
"""

import json
import re
from pathlib import Path

from src import config, improver


def load_settings() -> dict:
    """{"default": {setting: value}, "options": {setting: {value: sentence}}}."""
    return json.loads((config.PROMPTS_DIR / "constrained" / "settings.json").read_text())


def initial(run_dir: Path) -> dict:
    """The run's starting settings: the defaults, saved as prompts/v0.json (kept as is when a
    run resumes), plus the filled prompt as prompts/v0.txt."""
    path = run_dir / "prompts" / "v0.json"
    if not path.exists():
        path.write_text(json.dumps(load_settings()["default"], indent=2) + "\n")
    settings = json.loads(path.read_text())
    (run_dir / "prompts" / "v0.txt").write_text(to_prompt(settings))
    return settings


def to_prompt(settings: dict) -> str:
    """The tutor's system prompt: the template filled with each setting's sentence. Empty
    sentences leave no gap, so the defaults give exactly prompts/prompt_only/tutor_v0.txt."""
    options = load_settings()["options"]
    text = config.fill_prompt("constrained/tutor_template.txt",
                              **{name: options[name][value] for name, value in settings.items()})
    return " ".join(text.split()) + "\n"


def propose(current: dict, opt_records: list, run_dir: Path, i: int, past: list):
    """Ask Claude for new settings that change at least one setting and repeat no earlier
    candidate. `past` lists the earlier candidates in this run (shown with their
    optimization-split scores).
    Saves Claude's reply to improver_iter{i}.txt, the settings to prompts/v{i}.json and the
    filled prompt to prompts/v{i}.txt. Returns (settings, usage). An invalid reply gets one
    retry that tells Claude what was wrong (saved to improver_iter{i}_retry.txt)."""
    return propose_settings(current, opt_records, run_dir, i, past, load_settings()["options"],
                            to_prompt)


def propose_settings(current: dict, opt_records: list, run_dir: Path, i: int, past: list,
                     options: dict, render, about: dict = None):
    """propose() for any settings: `options` is {setting: {value: text}}, `render` turns
    settings into the tutor's prompt, and `about` optionally describes each setting (the
    combined mode's settings, src/combined.py, which Claude designs itself)."""
    options_text = "\n".join(
        f"- {name}:{' ' + about[name] if about and about.get(name) else ''}\n"
        + "\n".join(f"  - {value}: {sentence or '(adds no sentence)'}" for value, sentence in values.items())
        for name, values in options.items())
    prompt = config.fill_prompt("constrained/improver.txt", options=options_text,
                                current_settings=json.dumps(current),
                                current_prompt=render(current).strip(),
                                past="\n".join(f"- {p['version']}: {json.dumps(p['tutor'])} "
                                                f"({'kept' if p['accepted'] else 'not kept'}; "
                                                f"optimization score {improver.score_text(p['opt'])})"
                                                for p in past) or "None yet.",
                                **improver.feedback(opt_records))
    usage, note = {}, ""
    for out_path in [run_dir / f"improver_iter{i}.txt", run_dir / f"improver_iter{i}_retry.txt"]:
        text, call_usage = improver.ask(prompt + note, out_path)
        for key, value in call_usage.items():
            usage[key] = usage.get(key, 0) + value
        match = re.search(r"<settings>(.*?)</settings>", text, re.DOTALL)
        try:
            settings = json.loads(match.group(1)) if match else None
        except json.JSONDecodeError:
            settings = None
        n_changed = sum(settings.get(k) != v for k, v in current.items()) if settings else 0
        if settings is None:
            error = "there is no valid JSON object inside <settings>...</settings>"
        elif set(settings) != set(options) or any(v not in options[k] for k, v in settings.items()):
            error = f"invalid settings {settings}"
        elif n_changed == 0:
            error = "it changes no settings, but must change at least one"
        elif any(settings == p["tutor"] for p in past):
            error = "these settings were already proposed earlier in this run"
        else:
            break
        note = f"\n\nYour previous reply was invalid: {error}. Reply again in the required format."
    else:
        raise ValueError(f"{out_path}: {error}")
    (run_dir / "prompts" / f"v{i}.json").write_text(json.dumps(settings, indent=2) + "\n")
    (run_dir / "prompts" / f"v{i}.txt").write_text(render(settings))
    return settings, usage
