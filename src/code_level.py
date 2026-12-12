"""Code-level mode: the tutor is a short Python file, and Claude rewrites the whole file.

The file defines PROMPT (its system prompt) and
    reply(problem, answer, solution, messages, state, call_tutor) -> str,
the tutor's next message. `state` is a dict kept across the turns of one conversation (the
tutor's only memory besides the messages), and `call_tutor(system, chat)` is one call to the
tutor model, at most MAX_TUTOR_CALLS per turn. The starting tutor makes exactly the same
single call as the original prompt.

Before a candidate is run, check() makes sure it defines PROMPT and reply, imports only
ALLOWED_IMPORTS, avoids FORBIDDEN_NAMES and dunder names, and runs on a few sample turns with
a fake model (in a subprocess with a time limit). These are guardrails against mistakes, not a
security sandbox.

Prompts: prompts/code/tutor_v0.py (starting tutor), prompts/code/improver.txt.
"""

import ast
import builtins
import json
import re
import subprocess
import sys
from pathlib import Path

from src import config, improver, llm
from src.data import fmt_number, load_split

ALLOWED_IMPORTS = {"re", "json", "math"}
FORBIDDEN_NAMES = {"open", "exec", "eval", "compile", "__import__", "input", "breakpoint",
                   "globals", "locals", "vars", "getattr", "setattr", "delattr", "exit", "quit",
                   "help", "memoryview", "classmethod", "staticmethod", "property", "super"}
SAFE_BUILTINS = ["abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter", "float",
                 "frozenset", "hasattr", "int", "isinstance", "iter", "len", "list", "map", "max",
                 "min", "next", "ord", "chr", "pow", "range", "repr", "reversed", "round", "set",
                 "sorted", "str", "sum", "tuple", "zip", "Exception", "ValueError", "KeyError",
                 "IndexError", "TypeError", "ZeroDivisionError", "AttributeError", "True",
                 "False", "None"]
CHECK_TIMEOUT = 30  # seconds for the whole dry run
# Replies of the fake model in the dry run: the real model can return any text too.
FAKE_REPLIES = ["What did you do first?", '{"correct": false, "first_error": 2}', "YES",
                "Let's look at your second step again. What does that number stand for?"]


class TutorError(Exception):
    """A bug in a code tutor (as opposed to an API problem, which is re-raised as is)."""


def _import(name, *args, **kwargs):
    if name.split(".")[0] not in ALLOWED_IMPORTS:
        raise ImportError(f"import of {name} is not allowed")
    return builtins.__import__(name, *args, **kwargs)


def _namespace() -> dict:
    safe = {name: getattr(builtins, name) for name in SAFE_BUILTINS}
    safe.update(__import__=_import, __build_class__=builtins.__build_class__,
                print=lambda *args, **kwargs: None)
    return {"__builtins__": safe, "__name__": "tutor"}


def static_errors(code: str) -> list:
    """Rule violations found without running the code."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"syntax error: {e}"]
    errors = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            errors += [f"import of {n} is not allowed" for n in names
                       if n.split(".")[0] not in ALLOWED_IMPORTS]
        elif isinstance(node, ast.Name) and (node.id in FORBIDDEN_NAMES or node.id.startswith("__")):
            errors.append(f"use of {node.id} is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            errors.append(f"use of .{node.attr} is not allowed")
    top = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets
           if isinstance(t, ast.Name)}
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    if "PROMPT" not in top:
        errors.append("the file must assign PROMPT at the top level")
    if "reply" not in functions:
        errors.append("the file must define reply(problem, answer, solution, messages, state, call_tutor)")
    elif len(functions["reply"].args.args) != 6:
        errors.append("reply must take exactly 6 arguments: "
                      "problem, answer, solution, messages, state, call_tutor")
    return list(dict.fromkeys(errors))


def load(code: str):
    """Run the file in a restricted namespace and return its reply function."""
    namespace = _namespace()
    exec(compile(code, "tutor.py", "exec"), namespace)
    if not isinstance(namespace.get("PROMPT"), str):
        raise TutorError("PROMPT must be a string")
    return namespace["reply"]


def run_reply(code: str, scn: dict, messages: list, state: dict, call_model) -> tuple:
    """One turn: load the file and call reply. call_model(system, chat) does the model call.
    Returns (message, outputs of every call). A bug in the tutor raises TutorError; an
    exception from call_model itself (an API problem) is re-raised unchanged, even if the
    tutor's code caught it."""
    outputs, api_error = [], []

    def call_tutor(system, chat):
        """The call_tutor the tutor's code gets: validates the call, enforces MAX_TUTOR_CALLS
        and records the output."""
        if len(outputs) >= config.MAX_TUTOR_CALLS:
            raise TutorError(f"more than {config.MAX_TUTOR_CALLS} call_tutor calls in one turn")
        if not isinstance(system, str) or not isinstance(chat, list) or not all(
                isinstance(m, dict) and m.get("role") in ("user", "assistant")
                and isinstance(m.get("content"), str) for m in chat):
            raise TutorError("call_tutor needs (system: str, chat: list of "
                             "{'role': 'user'|'assistant', 'content': str})")
        try:
            text = call_model(system, chat)
        except Exception as e:
            api_error.append(e)
            raise
        outputs.append(text)
        return text

    view = [{"role": m["role"], "content": m["content"]} for m in messages]
    try:
        message = load(code)(scn["problem"], fmt_number(scn["answer"]), scn["answer_text"],
                             view, state, call_tutor)
    except Exception as e:
        if api_error:  # re-raise the API error itself, not the tutor's reaction to it
            raise api_error[0] from None
        if isinstance(e, TutorError):
            raise
        raise TutorError(f"{type(e).__name__}: {e}") from e
    if api_error:  # the tutor caught it, but the turn didn't run as intended
        raise api_error[0]
    if not isinstance(message, str) or not message.strip():
        raise TutorError(f"reply returned {message!r} instead of a non-empty string")
    return message.strip(), outputs


class CodeTutor:
    """A code tutor as conversation.run_conversation uses it: called once per turn."""

    def __init__(self, code: str):
        self.code = code

    def __call__(self, scn, messages, state, usage=None, seed=None):
        def call_model(system, chat):
            """One call to the tutor model, with the code's system prompt and chat."""
            return llm.chat(config.TUTOR_MODEL, [{"role": "system", "content": system}, *chat],
                            config.TUTOR_TEMPERATURE, usage=usage, seed=seed)
        return run_reply(self.code, scn, messages, state, call_model)


def dry_run_errors(code: str, scenarios: list, timeout: int = CHECK_TIMEOUT) -> list:
    """Run reply on sample turns with a fake model, in a subprocess with a time limit."""
    payload = json.dumps({"code": code, "scenarios": scenarios})
    try:
        out = subprocess.run([sys.executable, "-m", "src.code_level"], input=payload,
                             capture_output=True, text=True, timeout=timeout, cwd=config.ROOT)
    except subprocess.TimeoutExpired:
        return [f"the sample turns took more than {timeout} seconds (an infinite loop?)"]
    try:
        return json.loads(out.stdout.strip().splitlines()[-1])["errors"]
    except (IndexError, KeyError, json.JSONDecodeError):
        return [f"the sample run crashed: {out.stderr.strip()[-500:]}"]


def _dry_run(code: str, scenarios: list) -> list:
    """Two turns per scenario, sharing state, as in a real conversation."""
    k = iter(range(10 ** 6))

    def fake(system, chat):
        """The fake model: cycles through FAKE_REPLIES."""
        return FAKE_REPLIES[next(k) % len(FAKE_REPLIES)]

    for scn in scenarios:
        state = {}
        messages = [{"role": "student", "content": f"{scn['incorrect_solution']}\n"
                                                   f"Final answer: {fmt_number(scn['wrong_answer'])}"}]
        try:
            message, _ = run_reply(code, scn, messages, state, fake)
            messages += [{"role": "tutor", "content": message},
                         {"role": "student", "content": "I'm not sure what you mean. Final answer: 3"}]
            run_reply(code, scn, messages, state, fake)
        except TutorError as e:
            return [str(e)]
    return []


def check(code: str) -> list:
    """All automated checks; returns the problems found (empty if the code passes)."""
    errors = static_errors(code)
    if errors:
        return errors
    scenarios = load_split("opt")[:3]
    return dry_run_errors(code, scenarios)


def initial_code() -> str:
    """The starting tutor: the original prompt, in one call."""
    return (config.PROMPTS_DIR / "code" / "tutor_v0.py").read_text()


def initial(run_dir: Path) -> str:
    """The run's starting code, saved as prompts/v0.py (kept as is when a run resumes)."""
    path = run_dir / "prompts" / "v0.py"
    if not path.exists():
        path.write_text(initial_code())
    return path.read_text()


def to_prompt(code: str) -> CodeTutor:
    """What evaluate() runs: the code tutor (the other modes return a prompt string)."""
    return CodeTutor(code)


def format_with_calls(messages: list) -> str:
    """A transcript plus each tutor turn's hidden call outputs, for Claude only."""
    lines = []
    for m in messages:
        lines.append(f"{m['role'].capitalize()}: {m['content']}")
        for j, out in enumerate(m.get("calls", []), 1):
            short = out if len(out) <= 500 else out[:500] + " ..."
            lines.append(f"  (hidden call {j} output: {short})")
    return "\n\n".join(lines)


def propose(current: str, opt_records: list, run_dir: Path, i: int, past: list):
    """Ask Claude for a new tutor file. Saves Claude's reply to improver_iter{i}.txt and the code
    to prompts/v{i}.py. A file that fails check() gets one retry that shows Claude the problems
    (improver_iter{i}_retry.txt); if the retry fails too, the problems are saved to
    prompts/v{i}.errors.txt and (None, usage) is returned: a wasted step.
    Returns (code, usage)."""
    def past_entry(p):
        """One earlier candidate, as Claude sees it: its code and score, or why it failed."""
        head = f"{p['version']} ({'kept' if p['accepted'] else 'not kept'}; "
        if p["tutor"] is None:
            errors = (run_dir / "prompts" / f"{p['version']}.errors.txt").read_text().strip()
            return head + f"failed the automated checks: {errors})"
        return (head + f"optimization score {improver.score_text(p['opt'])}):\n"
                f"<past_code>\n{p['tutor'].strip()}\n</past_code>")

    prompt = config.fill_prompt("code/improver.txt", current_code=current.strip(),
                                max_calls=config.MAX_TUTOR_CALLS,
                                imports=", ".join(sorted(ALLOWED_IMPORTS)),
                                past="\n\n".join(map(past_entry, past)) or "None yet.",
                                **improver.feedback(opt_records, format_with_calls))
    usage, note = {}, ""
    for out_path in [run_dir / f"improver_iter{i}.txt", run_dir / f"improver_iter{i}_retry.txt"]:
        text, call_usage = improver.ask(prompt + note, out_path)
        for key, value in call_usage.items():
            usage[key] = usage.get(key, 0) + value
        match = re.search(r"<code>(.*?)</code>", text, re.DOTALL)
        code = re.sub(r"^\s*```(?:python)?\s*\n|\n\s*```\s*$", "", match.group(1)) if match else ""
        errors = check(code) if code.strip() else ["there is no code inside <code>...</code>"]
        if not errors:
            (run_dir / "prompts" / f"v{i}.py").write_text(code.strip() + "\n")
            return code.strip() + "\n", usage
        note = ("\n\nYour previous reply failed the automated checks:\n"
                + "\n".join(f"- {e}" for e in errors) + "\nReply again in the required format.")
    (run_dir / "prompts" / f"v{i}.errors.txt").write_text("\n".join(errors) + "\n")
    return None, usage


if __name__ == "__main__":  # the dry run, in its own process (see dry_run_errors)
    job = json.loads(sys.stdin.read())
    print(json.dumps({"errors": _dry_run(job["code"], job["scenarios"])}))
