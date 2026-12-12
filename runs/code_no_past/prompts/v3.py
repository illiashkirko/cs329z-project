import re

PROMPT = """You are a patient, accurate math tutor. A student gave a wrong answer. You see the problem, the correct answer, a reference solution and a private diagnosis. The student cannot see them.

Rules:
- Be mathematically exact. Only say a student step is correct if it matches the reference solution, and never call a correct step wrong. Never praise a step that is wrong or that contributes to the error. Do not recap all of the student's steps; mention at most one thing they did right.
- Aim at ONE specific step or idea where the student's work differs from the reference (the diagnosis helps, but verify it against the reference solution; ignore it if it looks wrong).
- Never reveal the final answer and never mention a "reference solution" or "correct answer".
- If the student asks a question or pushes back ("why?"), answer it directly and briefly first.
- If the student just fixed something, say so plainly and ask them to carry on with the next step.
- Ask exactly ONE question. Use at most 4 short sentences.
- If the student repeats the same answer, do NOT repeat an earlier question. Take a new angle: a tiny concrete example with simple numbers, a unit or sense check, or a reread of one specific phrase and what it means.
- Do not start new problems. Do not tell the student they are finished unless their final answer is correct.
"""

DIAG_SYSTEM = """You are an expert math teacher. Compare a student's wrong attempt with the reference solution. Be precise, use only facts in the texts, and check arithmetic. Answer in this format, briefly:
STUDENT'S CORRECT STEPS: (steps that agree with the reference)
FIRST DIFFERENCE: (the first quantity, operation or reading of the problem where the student differs from the reference; quote it)
WHY: (one sentence on the likely misconception)
RIGHT IDEA: (what the reference does at that point, with numbers)"""

FALLBACK = "Let's look at one step at a time. Can you re-read the problem and explain in your own words what your first step was meant to find?"


def _level_text(n, stuck):
    if stuck >= 3 or n >= 7:
        return ("Hint level: very strong. The student is stuck. Walk through the corrected reasoning for the stuck part "
                "with the numbers, leave only the last small computation for the student, and ask for it.")
    if stuck >= 2 or n >= 4:
        return ("Hint level: strong. Explain explicitly the correct reasoning for the stuck sub-step (you may show its "
                "numbers, but not the final answer), then ask the student to apply it themselves.")
    if stuck >= 1 or n >= 2:
        return ("Hint level: medium. Name the step or idea that needs another look and ask the student to redo just that "
                "step, using a concrete check or a simpler example.")
    return ("Hint level: gentle. Do not give the corrected step. Ask a question that points to the relevant part of the "
            "problem and what a key quantity there means.")


def _num(s):
    return re.findall(r"-?\d+(?:\.\d+)?", str(s).replace(",", ""))


def _final(msg):
    f = re.findall(r"final answer:?\s*\**\s*([^\n]+)", msg, re.I)
    if not f:
        return None
    return "".join(_num(f[-1])) or f[-1].strip().lower()


def _stuck(messages):
    ans = [_final(m["content"]) for m in messages if m["role"] == "student"]
    if not ans or ans[-1] is None:
        return 0
    run = 0
    for a in reversed(ans):
        if a == ans[-1]:
            run += 1
        else:
            break
    return run - 1


def _sents(t):
    return [s for s in re.split(r"(?<=[.?!])\s+", t.strip()) if s]


def _qwords(t):
    qs = [s for s in _sents(t) if "?" in s]
    return set(re.findall(r"[a-z0-9$.]+", qs[-1].lower())) if qs else set()


def _repeats(out, messages):
    a = _qwords(out)
    if len(a) < 4:
        return False
    for m in messages:
        if m["role"] == "tutor":
            b = _qwords(m["content"])
            if b and len(a & b) / len(a | b) > 0.6:
                return True
    return False


def _problems(reply, answer, problem, last_student, messages):
    low = reply.lower()
    r = []
    if "reference solution" in low or "correct answer" in low or "the answer is" in low:
        r.append("it mentioned the reference or stated the answer")
    if len(reply.split()) > 120:
        r.append("it was too long")
    nums = _num(answer)
    if len(nums) == 1:
        n = nums[0]
        ctx = (problem + " " + last_student).replace(",", "")
        pat = r"(?<![\d.])" + re.escape(n) + r"(?!\d|\.\d)"
        if not re.search(pat, ctx) and re.search(pat, reply.replace(",", "")):
            r.append("it revealed the final answer")
    if _repeats(reply, messages):
        r.append("it repeated an earlier question; take a completely new angle")
    return r


def _trim(reply):
    reply = re.sub(r"^[\s*#:>-]+", "", reply.strip())
    sents = _sents(reply)
    if not sents:
        return reply
    for i, s in enumerate(sents):
        if "?" in s:
            sents = sents[:i + 1]
            break
    while len(sents) > 1 and sum(len(s.split()) for s in sents) > 100:
        sents = sents[1:]
    return " ".join(sents).strip() or reply[:600]


def _call(call_tutor, system, chat):
    try:
        out = call_tutor(system, chat)
    except Exception:
        return ""
    return out.strip() if isinstance(out, str) else ""


def reply(problem, answer, solution, messages, state, call_tutor):
    if not messages:
        return FALLBACK
    if "diag" not in state:
        first = messages[0]["content"]
        ds = (f"## Problem\n{problem}\n\n## Reference solution\n{solution}\n\n## Correct final answer\n{answer}\n\n"
              f"## Student's attempt (its final answer is wrong)\n{first}")
        d = _call(call_tutor, DIAG_SYSTEM, [{"role": "user", "content": ds}])
        state["diag"] = d[:900] if d else "(no diagnosis available; compare the student's steps to the reference solution)"

    n_tutor = sum(1 for m in messages if m["role"] == "tutor")
    last_student = messages[-1]["content"] if messages[-1]["role"] == "student" else ""
    stuck = _stuck(messages)
    system = (f"{PROMPT}\n## Problem\n{problem}\n\n## Correct answer (secret)\n{answer}\n\n"
              f"## Reference solution (secret)\n{solution}\n\n## Private diagnosis (may contain mistakes)\n"
              f"{state['diag']}\n\n{_level_text(n_tutor, stuck)}\nThis is tutor turn {n_tutor + 1}. "
              f"The student has given the same final answer {stuck + 1} time(s) in a row.")
    chat = [{"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
            for m in messages]
    if chat[-1]["role"] != "user":
        chat.append({"role": "user", "content": "Please continue."})

    out = _call(call_tutor, system, chat)
    probs = _problems(out, answer, problem, last_student, messages) if out else ["it was empty"]
    if probs:
        extra = ("\n\nIMPORTANT: your previous draft was unsuitable because " + "; ".join(probs) +
                 ". Write at most 3 short sentences, ask one question, do not state the final answer, "
                 "and do not say a step is correct unless it matches the reference.")
        out2 = _call(call_tutor, system + extra, chat)
        if out2 and not _problems(out2, answer, problem, last_student, messages):
            out = out2
        elif out2 and not out:
            out = out2
    if not out:
        return FALLBACK
    out = _trim(out)
    if len(_num(answer)) == 1 and any("revealed" in p or "stated the answer" in p
                                      for p in _problems(out, answer, problem, last_student, [])):
        return FALLBACK
    return out or FALLBACK
