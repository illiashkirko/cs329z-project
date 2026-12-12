import re

PROMPT = """You are a warm, accurate math tutor talking to a student who made a mistake. You have private notes (correct answer, reference solution, diagnosis). The student cannot see them.
Rules:
- Speak directly to the student ("you"). Write at most 3 short sentences, then end with exactly one concrete question.
- Respond to what the student just said. If they defend a step and it is actually fine, say so briefly and move to the real faulty step.
- Only call something wrong if the notes say it is wrong. Never invent errors in correct steps and never re-check arithmetic that the notes call fine. Double-check every number you state; use only numbers from the problem or the student's work.
- Focus on the ONE faulty step (a misreading, a wrong assumption, a wrong operation, a missing quantity or an arithmetic slip). Quote the relevant words of the problem.
- If the student asks which step is wrong, name that step plainly and say what the problem says about it.
- Never praise a wrong final answer. Never state the final answer. Never mention notes, "reference solution", "correct answer" or "diagnosis".
- Do not start a new problem. Do not repeat a question or hint already given; if the student answered it, build on their answer."""

_N = r"\$?\d[\d,]*(?:\.\d+)?"
_CHAIN = re.compile(_N + r"(?:\s*[x×*/÷+\-]\s*" + _N + r")+\s*=\s*" + _N)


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
    return re.sub(r"^\s*(Tutor|Assistant)\s*:\s*", "", t or "").strip()


def _eval(nums, ops):
    terms, signs = [nums[0]], [1]
    for op, n in zip(ops, nums[1:]):
        if op in "+-":
            terms.append(n)
            signs.append(1 if op == "+" else -1)
        elif op in "x×*":
            terms[-1] *= n
        else:
            if n == 0:
                return None
            terms[-1] /= n
    return sum(s * t for s, t in zip(signs, terms))


def _arith(text):
    bad = []
    for m in _CHAIN.finditer(text or ""):
        if text[m.end():m.end() + 1] == "%":
            continue
        lhs, rhs = m.group(0).split("=")
        nums = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", lhs)]
        ops = re.findall(r"[x×*/÷+\-]", lhs)
        r = _nums(rhs)
        if len(ops) != len(nums) - 1 or not r:
            continue
        v = _eval(nums, ops)
        if v is not None and abs(v - r[0]) > max(0.02, 0.005 * abs(v)):
            bad.append("'%s' is an arithmetic mistake (the left side equals %s)" % (m.group(0).strip(), ("%.4g" % v)))
    return bad[:2]


def _missing(problem, solution, attempt):
    seen = set(round(x, 3) for x in _nums(problem) + _nums(attempt))
    out = []
    for x in _nums(solution):
        k = round(x, 3)
        if k not in seen and k not in out:
            out.append(k)
    return [("%g" % x) for x in out[:6]]


def _bad(out, answer, student_text):
    if not out:
        return True
    low = out.lower()
    if "reference solution" in low or "correct answer" in low or "diagnosis" in low or "the student" in low:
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
        if fin is not None and ans and _same(fin, ans[-1]):
            return "Yes, that's right, nice work. You went back to the step that was off and fixed your reasoning."

        if "diag" not in state:
            facts = _arith(first)
            miss = _missing(problem, solution, first)
            extra = ""
            if facts:
                extra += "\nVerified by computer: " + "; ".join(facts) + "."
            if miss:
                extra += "\nNumbers in the reference solution that the student never used or computed: " + ", ".join(miss) + "."
            dsys = ("You are an expert math teacher. Use the reference solution to find exactly where a student's attempt goes wrong. "
                    "Check each student calculation yourself; if a step matches the reference solution it is FINE, never call it wrong. "
                    "Answer in under 120 words with these labels:\n"
                    "WRONG STEP: the first step where the student departs from the reference solution (quote it), e.g. a misread fact, "
                    "a missing quantity, a wrong operation, or an arithmetic slip.\n"
                    "RIGHT IDEA: what should be done there instead and why, using facts from the problem.\n"
                    "FINE STEPS: the student's steps that are correct.\n"
                    "MISCONCEPTION: one sentence.\n"
                    "QUESTION: one short question about a fact in the problem that helps the student notice the error without giving the answer.")
            din = (f"Problem:\n{problem}\n\nReference solution:\n{solution}\n\nFinal answer: {answer}\n\n"
                   f"Student attempt:\n{first}{extra}")
            state["diag"] = (_call(call_tutor, dsys, [{"role": "user", "content": din}])[:1000] + extra)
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
                    "(not the final answer). Then ask the student to redo just that step and continue.")

        status = ("The student's latest final answer is INCORRECT. Do not praise it." if fin is not None
                  else "The student's latest message gave no clear final answer; judge it from the diagnosis.")
        if repeats >= 2:
            status += (" The student has repeated the same wrong answer %d times and is not convinced. Do NOT repeat earlier hints; "
                       "name the faulty step directly and use a different angle (a concrete check or a small calculation)." % repeats)
        low = last.lower()
        if "don't see" in low or "do not see" in low or "which step" in low or "don't understand" in low:
            status += " The student is pushing back and asking what is wrong: name the exact faulty step and what the problem says about it."
        facts = _arith(last)
        if facts:
            status += " Verified by computer in the student's latest message: " + "; ".join(facts) + "."

        system = (f"{PROMPT}\n\n## Problem\n{problem}\n\n## Correct final answer (secret)\n{answer}\n\n"
                  f"## Reference solution (secret)\n{solution}\n\n## Diagnosis (secret)\n{diag}\n\n"
                  f"## Status\n{status}\n\n## {hint}")
        chat = [{"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
                for m in messages[-6:]]
        while chat and chat[0]["role"] != "user":
            chat = chat[1:]
        if not chat or chat[-1]["role"] != "user":
            chat = [{"role": "user", "content": last or first or "Please help."}]

        out = _clean(_call(call_tutor, system, chat))
        stext = " ".join(students)
        if _bad(out, answer, stext) or len(out.split()) > 130:
            out2 = _clean(_call(call_tutor, system + "\n\nIMPORTANT: keep it under 70 words, speak to 'you', do not state the final answer, "
                                "and do not mention secret notes.", chat))
            out = out2 if out2 and not _bad(out2, answer, stext) else ""
        if not out:
            q = re.search(r"QUESTION:\s*(.+)", diag)
            qt = q.group(1).strip().split("\n")[0] if q else ""
            if qt and "?" in qt and not _bad(qt, answer, stext):
                out = "Let's slow down and check one step. " + qt
            else:
                out = ("Let's check one step at a time. Which sentence of the problem did you use for your first step, "
                       "and does your step match exactly what it says?")
        return out
    except Exception:
        return "Let's look at your first step again. What does the problem tell us there, and how did you use it?"
