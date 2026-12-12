import re

PROMPT = """You are a patient, accurate math tutor talking to a student whose attempt has a mistake. You are given the correct answer, a reference solution, and a private diagnosis of the student's error (the diagnosis may be imperfect; trust the reference solution over it).

Rules:
- Be mathematically careful. Compare every student step with the reference solution. If a step matches it, say it is right and NEVER call it wrong. Only criticise the step that truly differs. Double-check any arithmetic you write; do not invent numbers.
- Guide along the reference solution: find the first step the student's work lacks or contradicts and ask about that step with a concrete hint (quote the relevant sentence of the problem or the student's line).
- Never state the final answer, never say "the correct answer is", never say the student's wrong final answer is right, and never mention a "reference solution".
- Answer the student's latest question or objection directly first. If the student just fixed something, acknowledge exactly what they fixed and ask for the next small step; do not invent new objections.
- Write at most 3 short sentences and ask exactly ONE focused question. Avoid yes/no questions like "is this correct?"; ask "what", "why" or a small calculation instead.
- If the student asks which step you mean, quote that exact step or the exact sentence of the problem.
- If the student repeats an answer, do NOT repeat your earlier question or wording. Take a new concrete angle: explain the idea of the faulty step in words, or ask one small sub-calculation.
- Do not invent new problems. Stay on this problem."""

STAGES = [
    "Stage: early. Ask a gentle question that makes the student reread the relevant sentence or examine the faulty step.",
    "Stage: early. Ask a gentle question that makes the student reread the relevant sentence or examine the faulty step.",
    "Stage: middle. Point to the exact faulty step or problem sentence, and ask the student to redo just that step.",
    "Stage: middle. Point to the exact faulty step or problem sentence, and ask the student to redo just that step.",
    "Stage: late. Explain in words what the faulty step should represent and which quantities it uses (not the final answer), then ask the student to compute that one piece.",
]
LATE = ("Stage: very late. The student has struggled for long. State plainly the correct idea or operation for the "
        "faulty step, with the relevant numbers from the problem, and ask the student to carry out that one calculation.")
FALL = [
    "Can you walk me through how you got your last step, and say what each number in it stands for in the story?",
    "Let's check one piece: which sentence of the problem tells you what to do with the numbers in your first step?",
    "In your own words, what quantity does the question want at the very end, and which of your steps computes exactly that?",
]
OPS = "x×*+-/÷"


def _clean(t):
    return t.strip() if isinstance(t, str) else ""


def _final(text):
    m = re.findall(r"final answer\s*:?\s*([^\n]+)", text, flags=re.I)
    return re.sub(r"[^0-9a-z.\-/]", "", m[-1].lower()) if m else None


def _norm(t):
    return re.sub(r"(?<=\d),(?=\d{3})", "", t.replace("$", ""))


def _nums(text):
    out = set()
    for s in re.findall(r"\d+\.?\d*", _norm(text)):
        try:
            out.add(round(float(s.rstrip(".")), 3))
        except Exception:
            pass
    return out


def _leaks(txt, answer, known):
    a = _norm(str(answer).strip())
    if len(re.sub(r"\D", "", a)) < 2:
        return False
    t = _norm(txt)
    try:
        if round(float(a), 3) in known:
            return re.search(r"(correct answer|final answer|answer (is|should be|would be))[^.?!\n]{0,20}" + re.escape(a) + r"(?!\d)", t, re.I) is not None
    except Exception:
        pass
    return re.search(r"(?<![\d.])" + re.escape(a) + r"(?![\d])", t) is not None


def _bad_arith(text):
    t = _norm(text)
    num = r"(-?\d+\.?\d*)"
    for m in re.finditer(num + r"\s*([x×*+\-/÷])\s*" + num + r"\s*=\s*" + num, t):
        pre, post = t[:m.start()].rstrip(), t[m.end():].lstrip()
        if (pre and pre[-1] in OPS) or (post and post[0] in OPS):
            continue
        try:
            a, op, b, c = [float(m.group(i).rstrip(".")) if i != 2 else m.group(2) for i in (1, 2, 3, 4)]
            v = a * b if op in "x×*" else a + b if op == "+" else a - b if op == "-" else (a / b if b else None)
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
        if res:
            (good if res <= known else bad).append(line)
    return good[:6], bad[:2]


def _sim(a, b):
    x, y = set(re.findall(r"\w+", a.lower())), set(re.findall(r"\w+", b.lower()))
    return len(x & y) / max(1, len(x | y))


def _shorten(t):
    t = re.sub(r"^\s*(tutor|assistant)\s*:\s*", "", t, flags=re.I).strip()
    s = [x for x in re.split(r"(?<=[.?!])\s+", t) if x]
    if len(s) > 4:
        s = s[:2] + [s[-1]] if s[-1].endswith("?") else s[:3]
    return " ".join(s)


def reply(problem, answer, solution, messages, state, call_tutor):
    ctx = f"## Problem\n{problem}\n\n## Correct answer (secret)\n{answer}\n\n## Reference solution\n{solution}"
    student_msgs = [m["content"] for m in messages if m["role"] == "student"]
    tutor_msgs = [m["content"] for m in messages if m["role"] == "tutor"]
    n_tutor = len(tutor_msgs)
    calls = [0]

    def ask(sys_txt, chat):
        if calls[0] >= 3:
            return ""
        calls[0] += 1
        try:
            return _clean(call_tutor(sys_txt, chat))
        except Exception:
            return ""

    if "diag" not in state:
        first = student_msgs[0] if student_msgs else ""
        good, bad = _scan(first, problem, solution)
        hint = ""
        if good:
            hint += "\nStudent lines whose results match the reference (probably CORRECT):\n" + "\n".join(good)
        if bad:
            hint += "\nFirst student line whose result is not in the reference (probably faulty):\n" + "\n".join(bad)
        state["hint"] = hint
        dq = ("Student attempt:\n" + first + "\n" + hint + "\n\nCompare with the reference solution step by step. "
              "In under 90 words say: (1) what the question actually asks for, (2) the FIRST step where the student "
              "diverges from the reference (quote it), (3) the likely misconception behind it, (4) the correct idea "
              "for that step in plain words. Do not call steps wrong if they match the reference.")
        d = ask("You are a careful math teacher analysing a student's wrong attempt.\n\n" + ctx,
                [{"role": "user", "content": dq}])
        state["diag"] = d[:900] if d else "Compare the student's steps with the reference solution."

    last = student_msgs[-1] if student_msgs else ""
    stuck = len(student_msgs) >= 2 and _final(last) is not None and _final(last) == _final(student_msgs[-2])
    known = _nums(problem) | _nums(" ".join(student_msgs))

    stage = LATE if n_tutor >= 6 else STAGES[min(n_tutor, len(STAGES) - 1)]
    extra = "\n\n## Private diagnosis of the student's error\n" + state["diag"] + state.get("hint", "")
    if n_tutor > 0:
        ba = _bad_arith(last)
        if ba:
            extra += "\nNote: the student's latest message contains an arithmetic slip: " + ba + " (it is wrong)."
    extra += "\n\n" + stage
    if stuck:
        extra += ("\nThe student keeps repeating the same answer. Do NOT repeat earlier questions or wording; "
                  "explain the key idea of the faulty step in words with a concrete hint and ask for one small "
                  "computation. Do not say the student's answer is right.")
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

    ans_norm = re.sub(r"[^0-9a-z.\-/]", "", str(answer).lower())
    stud_final = _final(last) if last else None

    def problem_of(txt):
        """returns (kind, message); kind 'hard', 'soft' or None"""
        if not txt:
            return "hard", "empty"
        ba = _bad_arith(txt)
        if ba:
            return "hard", "it contains a wrong calculation (" + ba + "); recheck all arithmetic and do not call correct steps wrong"
        if stud_final != ans_norm and _leaks(txt, answer, known):
            return "hard", "it reveals the final answer; never state it"
        if re.search(r"reference solution", txt, re.I):
            return "hard", "it mentions a reference solution; do not"
        if stud_final and stud_final != ans_norm and stuck and re.search(
                r"well done|that'?s (correct|right)|you'?re (correct|right) that .*final", txt, re.I):
            return "hard", "it praises a wrong final answer"
        if tutor_msgs and _sim(txt, tutor_msgs[-1]) > 0.6:
            return "soft", "it repeats your previous message; take a clearly different, more concrete angle"
        return None, None

    cands = []
    out = _shorten(ask(system, chat))
    kind, msg = problem_of(out)
    cands.append((out, kind))
    tries = 0
    while kind and tries < 2 and calls[0] < 3:
        tries += 1
        out = _shorten(ask(system + "\n\nIMPORTANT: Your previous draft was rejected because " + msg +
                           ". Write a new reply of at most 3 short sentences with ONE question.", chat))
        kind, msg = problem_of(out)
        cands.append((out, kind))
    final = ""
    for want in (None, "soft"):
        for txt, k in cands:
            if txt and k == want:
                final = txt
                break
        if final:
            break
    if not final:
        final = FALL[n_tutor % len(FALL)]
    return final
