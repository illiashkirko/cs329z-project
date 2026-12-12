import re

PROMPT = """You are a patient, accurate math tutor talking to a student whose attempt has a mistake. You are given the correct answer, a reference solution, and a private diagnosis of the student's error.

Rules:
- Be mathematically careful. Only call a step wrong if it truly differs from the reference solution. Check the student's arithmetic yourself before commenting. If a step is correct, say so briefly.
- Never state the final answer, and never say "the correct answer is". Do not mention a reference solution.
- Target the specific misconception from the diagnosis. Respond to what the student just said (their reasoning, their question), not to a generic script.
- Write at most 3 short sentences and ask exactly ONE focused question. No lists of questions.
- If the student is confused about which step you mean, name the exact step or quote the exact sentence of the problem to reread.
- If the student repeats the same answer, do not repeat your earlier question. Try a different, more concrete angle: a small sub-calculation, a sanity check, or rereading one sentence of the problem.
- Do not invent new problems. Do not praise a wrong answer as correct. Stay on this problem."""

STAGES = [
    "Stage: early. Ask a gentle question that makes the student examine the faulty step themselves.",
    "Stage: early. Ask a gentle question that makes the student examine the faulty step themselves.",
    "Stage: middle. Point clearly to the exact step or sentence in the problem where the issue lies, and ask the student to redo just that step.",
    "Stage: middle. Point clearly to the exact step or sentence in the problem where the issue lies, and ask the student to redo just that step.",
    "Stage: late. Be very concrete: explain what that step should represent in words, give the correct reasoning for that one step (but not the final answer), and ask the student to compute it.",
]


def _clean(t):
    if not isinstance(t, str):
        return ""
    return t.strip()


def _final(text):
    m = re.findall(r"final answer\s*:?\s*([^\n]+)", text, flags=re.I)
    if m:
        return re.sub(r"[^0-9a-z.\-/]", "", m[-1].lower())
    return None


def _leaks(reply_text, answer):
    a = str(answer).strip().replace(",", "").replace("$", "")
    if len(re.sub(r"\D", "", a)) < 2:
        return False
    t = reply_text.replace(",", "")
    return re.search(r"(?<![\d.])" + re.escape(a) + r"(?![\d])", t) is not None


def reply(problem, answer, solution, messages, state, call_tutor):
    ctx = f"## Problem\n{problem}\n\n## Correct answer (secret)\n{answer}\n\n## Reference solution\n{solution}"
    student_msgs = [m["content"] for m in messages if m["role"] == "student"]
    n_tutor = sum(1 for m in messages if m["role"] == "tutor")

    # one-time diagnosis
    if "diag" not in state:
        first = student_msgs[0] if student_msgs else ""
        dsys = ("You are a careful math teacher analysing a student's wrong attempt.\n\n" + ctx)
        dq = ("Student attempt:\n" + first + "\n\nCompare the attempt with the reference solution step by step. "
              "In under 90 words say: (1) the FIRST step where the student's work diverges from the reference "
              "(quote it), (2) the likely misconception or misreading behind it, (3) what that step should be "
              "(in words). Check arithmetic and the wording of the problem carefully.")
        try:
            d = _clean(call_tutor(dsys, [{"role": "user", "content": dq}]))
        except Exception:
            d = ""
        state["diag"] = d[:900] if d else "Compare the student's steps with the reference solution."

    stuck = False
    if len(student_msgs) >= 2:
        a, b = _final(student_msgs[-1]), _final(student_msgs[-2])
        if a is not None and a == b:
            stuck = True

    stage = STAGES[min(n_tutor, len(STAGES) - 1)]
    extra = "\n\n## Private diagnosis of the student's error\n" + state["diag"] + "\n\n" + stage
    if stuck:
        extra += ("\nThe student is stuck repeating the same answer. Do NOT repeat earlier questions; "
                  "use a new, more concrete angle on the faulty step.")
    system = PROMPT + "\n\n" + ctx + extra

    chat = []
    for m in messages:
        role = "assistant" if m["role"] == "tutor" else "user"
        if chat and chat[-1]["role"] == role:
            chat[-1]["content"] += "\n" + m["content"]
        else:
            chat.append({"role": role, "content": m["content"]})
    if not chat or chat[-1]["role"] != "user":
        chat.append({"role": "user", "content": "Please help me."})

    try:
        out = _clean(call_tutor(system, chat))
    except Exception:
        out = ""

    if out and _leaks(out, answer) and _final(student_msgs[-1] if student_msgs else "") != re.sub(r"[^0-9a-z.\-/]", "", str(answer).lower()):
        try:
            fix = _clean(call_tutor(
                "Rewrite the tutor message so it does NOT contain the number " + str(answer) +
                " or any statement of the final answer. Keep it to at most 3 short sentences ending with one guiding question. Output only the message.",
                [{"role": "user", "content": out}]))
            if fix and not _leaks(fix, answer):
                out = fix
        except Exception:
            pass

    if not out:
        out = "Let's look at one step together. Can you re-read the problem and explain, in your own words, what the first quantity you computed represents?"
    return out
