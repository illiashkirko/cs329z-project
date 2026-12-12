import re

PROMPT = """You are a patient, accurate math tutor talking to a student whose attempt has a mistake. You are given the correct answer, a reference solution, and a private diagnosis of the student's error.

Rules:
- Be mathematically careful. Compare every student step with the reference solution. If a step matches it, say it is right and NEVER call it wrong. Only criticise the step that truly differs. Double-check any arithmetic you write.
- Never state the final answer, never say "the correct answer is", never confirm a wrong final answer, and do not mention a reference solution.
- Target the specific misconception from the diagnosis (often a misread sentence, a wrong operation, a double-counted or forgotten quantity, or answering a different question than the one asked). Respond directly to what the student just said, including answering their question.
- Write at most 3 short sentences and ask exactly ONE focused question.
- If the student asks which step you mean, quote that exact step or the exact sentence of the problem.
- If the student repeats an answer, do NOT repeat your earlier question or wording. Use a new concrete angle: a small sub-calculation, a simpler analogous quantity, or rereading what the question asks for.
- Do not invent new problems. Stay on this problem."""

STAGES = [
    "Stage: early. Ask a gentle question that makes the student examine the faulty step or reread what the question asks for.",
    "Stage: early. Ask a gentle question that makes the student examine the faulty step or reread what the question asks for.",
    "Stage: middle. Point to the exact faulty step or problem sentence, and ask the student to redo just that step.",
    "Stage: middle. Point to the exact faulty step or problem sentence, and ask the student to redo just that step.",
    "Stage: late. Be very concrete: explain in words what that step should represent and give the correct reasoning for that one step (not the final answer), then ask the student to compute the next small piece.",
]

OPS = "x×*+-/÷"


def _clean(t):
    return t.strip() if isinstance(t, str) else ""


def _final(text):
    m = re.findall(r"final answer\s*:?\s*([^\n]+)", text, flags=re.I)
    if m:
        return re.sub(r"[^0-9a-z.\-/]", "", m[-1].lower())
    return None


def _norm(t):
    t = t.replace("$", "")
    return re.sub(r"(?<=\d),(?=\d{3})", "", t)


def _nums(text):
    out = set()
    for s in re.findall(r"\d+\.?\d*", _norm(text)):
        try:
            out.add(round(float(s.rstrip(".")), 3))
        except Exception:
            pass
    return out


def _leaks(reply_text, answer):
    a = str(answer).strip().replace(",", "").replace("$", "")
    if len(re.sub(r"\D", "", a)) < 2:
        return False
    t = reply_text.replace(",", "")
    return re.search(r"(?<![\d.])" + re.escape(a) + r"(?![\d])", t) is not None


def _bad_arith(text):
    t = _norm(text)
    num = r"(-?\d+\.?\d*)"
    for m in re.finditer(num + r"\s*([x×*+\-/÷])\s*" + num + r"\s*=\s*" + num, t):
        pre = t[:m.start()].rstrip()
        post = t[m.end():].lstrip()
        if (pre and pre[-1] in OPS) or (post and post[0] in OPS):
            continue
        try:
            a, op, b, c = float(m.group(1).rstrip(".")), m.group(2), float(m.group(3).rstrip(".")), float(m.group(4).rstrip("."))
            if op in "x×*":
                v = a * b
            elif op == "+":
                v = a + b
            elif op == "-":
                v = a - b
            else:
                v = a / b if b else None
            if v is not None and abs(v - c) > max(0.02, 0.01 * abs(v)):
                return m.group(0)
        except Exception:
            continue
    return None


def _scan(first, problem, solution):
    known = _nums(solution) | _nums(problem)
    good, bad = [], []
    for line in first.split("\n"):
        line = line.strip()
        if "=" not in line or line.lower().startswith("final"):
            continue
        res = _nums(_norm(line).split("=")[-1])
        if not res:
            continue
        (good if res <= known else bad).append(line)
    return good[:6], bad[:2]


def _sim(a, b):
    x, y = set(re.findall(r"\w+", a.lower())), set(re.findall(r"\w+", b.lower()))
    return len(x & y) / max(1, len(x | y))


def reply(problem, answer, solution, messages, state, call_tutor):
    ctx = f"## Problem\n{problem}\n\n## Correct answer (secret)\n{answer}\n\n## Reference solution\n{solution}"
    student_msgs = [m["content"] for m in messages if m["role"] == "student"]
    tutor_msgs = [m["content"] for m in messages if m["role"] == "tutor"]
    n_tutor = len(tutor_msgs)

    if "diag" not in state:
        first = student_msgs[0] if student_msgs else ""
        good, bad = _scan(first, problem, solution)
        hint = ""
        if good:
            hint += "\nStudent lines whose results match the reference (probably CORRECT):\n" + "\n".join(good)
        if bad:
            hint += "\nFirst student line whose result is not in the reference (probably faulty):\n" + "\n".join(bad)
        state["hint"] = hint
        dsys = "You are a careful math teacher analysing a student's wrong attempt.\n\n" + ctx
        dq = ("Student attempt:\n" + first + "\n" + hint + "\n\nCompare with the reference solution step by step. "
              "In under 90 words say: (1) what the question actually asks for, (2) the FIRST step where the student "
              "diverges from the reference (quote it), (3) the likely misconception behind it, (4) what that step "
              "should be in words. Do not call steps wrong if they match the reference.")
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
    extra = "\n\n## Private diagnosis of the student's error\n" + state["diag"]
    extra += state.get("hint", "") + "\n\n" + stage
    if stuck:
        extra += ("\nThe student keeps repeating the same answer. Do NOT repeat earlier questions or wording; "
                  "explain the key idea of the faulty step in words and ask for one small concrete computation.")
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

    def gen(sys_txt):
        try:
            return _clean(call_tutor(sys_txt, chat))
        except Exception:
            return ""

    def problem_of(txt):
        if not txt:
            return "empty"
        if _bad_arith(txt):
            return "it contains a wrong calculation (" + _bad_arith(txt) + "); recheck all arithmetic and do not call correct steps wrong"
        stud_final = _final(student_msgs[-1]) if student_msgs else None
        ans_norm = re.sub(r"[^0-9a-z.\-/]", "", str(answer).lower())
        if _leaks(txt, answer) and stud_final != ans_norm:
            return "it reveals the final answer; never state it"
        if tutor_msgs and _sim(txt, tutor_msgs[-1]) > 0.6:
            return "it repeats your previous message; take a clearly different, more concrete angle"
        return None

    out = gen(system)
    prob = problem_of(out)
    if prob:
        out2 = gen(system + "\n\nIMPORTANT: Your previous draft was rejected because " + prob +
                   ". Write a new reply of at most 3 short sentences with ONE question.")
        if out2 and not problem_of(out2):
            out = out2
        elif out2 and not out:
            out = out2
        elif out and _leaks(out, answer):
            out = out2 if (out2 and not _leaks(out2, answer)) else ""

    if not out:
        out = "Let's look at one step together. Can you re-read the question and tell me, in your own words, what exactly it asks you to find?"
    return out
