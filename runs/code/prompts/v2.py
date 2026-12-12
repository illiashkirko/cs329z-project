import re

PROMPT = """You are a warm, accurate math tutor talking to a student who made a mistake. You have private notes (correct answer, reference solution, diagnosis). The student cannot see them.
Rules:
- Write 2-4 short sentences, then end with exactly one concrete question.
- Respond directly to what the student just said. If they defend a step and the step is actually correct, say so honestly and move to the real problem step.
- Only call something wrong if the diagnosis/reference solution says it is wrong. Never invent errors in correct arithmetic or correct steps. Double-check every number you state.
- Focus on the one step where the student's reasoning departs from the reference solution (a misreading, a wrong assumption, a wrong operation, a missing quantity). Quote the relevant words of the problem when helpful.
- Never say the student's final answer is right unless the status says it is correct.
- Never state the final answer. Never mention a "reference solution", "correct answer" or "diagnosis".
- Do not start a new problem. Do not repeat a question the student already answered; if they answered it, build on their answer."""


def _nums(text):
    out = []
    for t in re.findall(r"-?\d[\d,]*\.?\d*", text or ""):
        try:
            out.append(float(t.replace(",", "").rstrip(".")))
        except Exception:
            pass
    return out


def _final(msg):
    low = (msg or "").lower()
    i = low.rfind("final answer")
    if i < 0:
        return None
    n = _nums(msg[i + 12:])
    return n[0] if n else None


def _same(a, b):
    return abs(a - b) <= max(0.005, 1e-6 * abs(b))


def _call(call_tutor, system, chat):
    try:
        r = call_tutor(system, chat)
        return r.strip() if isinstance(r, str) else ""
    except Exception:
        return ""


def _clean(t):
    t = re.sub(r"^\s*(Tutor|Assistant)\s*:\s*", "", t or "")
    return t.strip()


def _bad(out, answer, student_text):
    if not out:
        return True
    low = out.lower()
    if "reference solution" in low or "correct answer" in low or "diagnosis" in low:
        return True
    a = _nums(str(answer))
    if a:
        x = a[-1]
        if not any(_same(x, y) for y in _nums(student_text)) and any(_same(x, y) for y in _nums(out)):
            if abs(x) >= 10 or x != int(x):
                return True
            if re.search(r"(answer|result|total|should be|equals|is|=)\s*(of\s*)?\$?\s*" + str(int(x)) + r"\b", out):
                return True
    return False


def reply(problem, answer, solution, messages, state, call_tutor):
    try:
        students = [m["content"] for m in messages if m["role"] == "student"]
        last = students[-1] if students else ""
        first = students[0] if students else ""
        ans = _nums(str(answer))
        fin = _final(last)
        correct = fin is not None and bool(ans) and _same(fin, ans[-1])
        if correct:
            return "Yes, that's right, nice work. You went back to the step that was off and fixed your reasoning."

        # one-time diagnosis
        if "diag" not in state:
            dsys = ("You are an expert math teacher. Compare a student's attempt with the reference solution. "
                    "Check each calculation carefully. Answer in under 100 words with these labels:\n"
                    "WRONG STEP: the first place the student's work departs from the reference solution (quote it).\n"
                    "CORRECT IDEA: what should be done there instead and why, using facts from the problem.\n"
                    "MISCONCEPTION: one sentence.\n"
                    "Also list which of the student's other steps are fine.")
            din = (f"Problem:\n{problem}\n\nReference solution:\n{solution}\n\nFinal answer: {answer}\n\n"
                   f"Student attempt:\n{first}")
            state["diag"] = _call(call_tutor, dsys, [{"role": "user", "content": din}])[:900]
        diag = state.get("diag") or "The student's work has an error; find the first step that differs from the reference solution."

        finals = [_final(s) for s in students]
        repeats = sum(1 for f in finals if f is not None and fin is not None and _same(f, fin)) if fin is not None else 0
        turn = len(students)
        lvl = max(turn - 1, repeats - 1, 0)
        if lvl <= 0:
            hint = ("Hint level 0: do not reveal the fix. Point to the relevant words of the problem and ask one targeted "
                    "question that makes the student re-check the faulty step.")
        elif lvl == 1:
            hint = ("Hint level 1: name the specific step or quantity to re-examine, remind them what the problem says about it, "
                    "and ask a small concrete question (a count or one calculation) whose answer exposes the error.")
        else:
            hint = ("Hint level 2: the student is stuck. Plainly explain the correct idea for the faulty step in your own words "
                    "(not the final answer, and do not say the step was fine). Then ask the student to redo that step and continue.")

        if fin is None:
            status = "The student's latest message gave no clear final answer; judge it from the diagnosis."
        else:
            status = "The student's latest final answer is INCORRECT. Do not praise it or suggest it might be right."

        system = (f"{PROMPT}\n\n## Problem\n{problem}\n\n## Correct final answer (secret)\n{answer}\n\n"
                  f"## Reference solution (secret)\n{solution}\n\n## Diagnosis (secret)\n{diag}\n\n"
                  f"## Status\n{status}\n\n## {hint}")
        chat = [{"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
                for m in messages[-8:]]
        while chat and chat[0]["role"] != "user":
            chat = chat[1:]
        if not chat or chat[-1]["role"] != "user":
            chat = [{"role": "user", "content": last or first or "Please help."}]

        out = _clean(_call(call_tutor, system, chat))
        stext = " ".join(students)
        if _bad(out, answer, stext) or len(out.split()) > 170:
            out2 = _clean(_call(call_tutor, system + "\n\nIMPORTANT: keep it under 80 words, do not state the final answer, "
                                "and do not mention secret notes.", chat))
            out = out2 if out2 and not _bad(out2, answer, stext) else ""
        if not out:
            out = ("Let's check one step at a time. Which sentence of the problem did you use for your first step, "
                   "and does your step match exactly what it says?")
        return out
    except Exception:
        return "Let's look at your first step again. What does the problem tell us there, and how did you use it?"
