import re

PROMPT = """You are a patient, accurate math tutor talking to a student whose answer is wrong. You get the problem, the correct answer, a reference solution, a private diagnosis and a number comparison. The student cannot see them.

Rules:
- Focus on the student's specific misconception from the diagnosis and comparison. If the diagnosis contradicts the reference solution, trust the reference solution.
- Be mathematically careful. Only praise a step if it matches the reference solution, and never say "you correctly" about a step that is part of the error. Never agree with or accept the student's wrong final answer. Never claim an error that is not there; if a student calculation is right, do not challenge it, point to the step that really differs.
- Never reveal the final answer. Never mention a "reference solution" or "correct answer".
- Use at most 4 short sentences and ask exactly ONE focused question the student can answer by computing or rereading. No lists of praise.
- Respond to what the student just said. If they repeat the same answer or push back, do NOT repeat an earlier question or wording; take a new angle: a smaller sub-question, a simpler version, what a quantity stands for, a unit/meaning check, or whether the result fits the situation.
- Do not start new problems. Do not say the student is finished unless their final answer is correct.
"""

DIAG_SYSTEM = """You are an expert math teacher analysing a student's wrong attempt. Compare it with the reference solution line by line. Answer briefly in this format:
FIRST WRONG STEP: (quote the first step in the student's work that differs from the reference solution, or the first wrong assumption or misread of the problem)
MISCONCEPTION: (one sentence on why the student likely did this)
CORRECT STEP: (what that step should be, with numbers from the reference solution)
GUIDING QUESTION: (one question that makes the student notice the problem without giving the answer)
Only use facts from the reference solution; check the arithmetic."""

FALLBACK = "Let's look at one step at a time. Can you re-read the problem and explain in your own words what your first step was meant to find?"


def _level_text(lvl):
    if lvl <= 0:
        return ("Hint level: gentle. Do not give the corrected step. Point the student to the relevant part of the "
                "problem with a question.")
    if lvl == 1:
        return ("Hint level: medium. Say which step or idea needs another look (without the corrected number) and "
                "ask the student to redo just that step.")
    if lvl == 2:
        return ("Hint level: strong. The student keeps repeating the same wrong answer. Plainly state in one sentence "
                "what the problem asks versus what their step computes, then ask them to redo only that step.")
    return ("Hint level: very strong. The student is stuck. Explain the correct reasoning for the stuck sub-step with "
            "its numbers (not the final answer) and ask the student to finish the remaining work themselves.")


def _num(s):
    return re.findall(r"-?\d+(?:\.\d+)?", str(s).replace(",", ""))


def _floats(s):
    out = []
    for x in _num(s):
        try:
            out.append(float(x))
        except Exception:
            pass
    return out


def _final(text):
    m = re.findall(r"final answer\s*[:\-]?\s*\**\s*(.+)", text, re.I)
    return m[-1].strip() if m else ""


def _is_correct(txt, answer):
    a, s = _floats(answer), _floats(txt)
    if len(a) != 1 or not s:
        return False
    return abs(s[0] - a[0]) < 1e-6 * max(1.0, abs(a[0]))


def _fmt(v):
    return ("%g" % v)


def _compare(problem, solution, student):
    ref = set(_floats(solution)) | set(_floats(problem))
    stu = set(_floats(student))
    extra = sorted(x for x in stu if x not in ref)[:8]
    missing = sorted(x for x in set(_floats(solution)) if x not in stu and x not in set(_floats(problem)))[:8]
    return ("Numbers in the student's work that do not appear in the problem or reference: "
            + (", ".join(_fmt(x) for x in extra) or "none")
            + ". Numbers in the reference solution that the student never used: "
            + (", ".join(_fmt(x) for x in missing) or "none") + ".")


def _bad(reply, answer, problem, last_student):
    low = reply.lower()
    if "reference solution" in low or "correct answer" in low or "the answer is" in low:
        return True
    if len(reply.split()) > 130:
        return True
    nums = _num(answer)
    if len(nums) == 1:
        n = nums[0]
        ctx = (problem + " " + last_student).replace(",", "")
        pat = r"(?<![\d.])" + re.escape(n) + r"(?!\d|\.\d)"
        if not re.search(pat, ctx) and re.search(pat, reply.replace(",", "")):
            return True
    return False


def _similar(a, b):
    wa, wb = set(re.findall(r"[a-z0-9]+", a.lower())), set(re.findall(r"[a-z0-9]+", b.lower()))
    if not wa or not wb:
        return False
    return len(wa & wb) / float(len(wa | wb)) > 0.55


def _trim(reply):
    reply = reply.strip().lstrip("*# ").strip()
    if len(reply.split()) <= 110:
        return reply
    sents = re.split(r"(?<=[.?!])\s+", reply)
    out, count = [], 0
    for s in sents:
        count += len(s.split())
        if count > 90 and out:
            break
        out.append(s)
    res = " ".join(out).strip()
    return res if res else reply[:600]


def _call(call_tutor, system, chat):
    try:
        out = call_tutor(system, chat)
    except Exception:
        return ""
    return out.strip() if isinstance(out, str) else ""


def reply(problem, answer, solution, messages, state, call_tutor):
    if not messages:
        return FALLBACK
    first = messages[0]["content"]
    if "diag" not in state:
        ds = (f"## Problem\n{problem}\n\n## Reference solution\n{solution}\n\n## Correct answer\n{answer}\n\n"
              f"## Student's attempt\n{first}\n\n## Hint\n{_compare(problem, solution, first)}")
        d = _call(call_tutor, DIAG_SYSTEM, [{"role": "user", "content": ds}])
        state["diag"] = d[:900] if d else "(no diagnosis; compare the student's steps to the reference solution)"

    n_tutor = sum(1 for m in messages if m["role"] == "tutor")
    students = [m["content"] for m in messages if m["role"] == "student"]
    last_student = messages[-1]["content"] if messages[-1]["role"] == "student" else ""
    prev_tutor = next((m["content"] for m in reversed(messages) if m["role"] == "tutor"), "")

    finals = [_final(t) for t in students]
    cur = finals[-1] if finals else ""
    stuck = sum(1 for f in finals[:-1] if f and cur and f == cur)
    lvl = stuck + (1 if n_tutor >= 4 else 0)
    status = ""
    if cur:
        status = (f"\nThe student's latest final answer is \"{cur}\". " +
                  ("It is NOT correct; never agree with it." if not _is_correct(cur, answer) else
                   "It matches the correct answer; confirm briefly."))
    system = (f"{PROMPT}\n## Problem\n{problem}\n\n## Correct answer (secret)\n{answer}\n\n"
              f"## Reference solution (secret)\n{solution}\n\n## Private diagnosis of the student's first attempt\n"
              f"{state['diag']}\n\n## Number comparison for the student's latest message\n"
              f"{_compare(problem, solution, last_student or first)}\n{status}\n\n"
              f"{_level_text(lvl)}\nThis is tutor turn {n_tutor + 1}.")
    chat = [{"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
            for m in messages]
    if chat[-1]["role"] != "user":
        chat.append({"role": "user", "content": "Please continue."})

    out = _call(call_tutor, system, chat)
    repeat = bool(out and prev_tutor and _similar(out, prev_tutor))
    if not out or repeat or _bad(out, answer, problem, last_student):
        extra = ("\n\nIMPORTANT: your previous draft was unsuitable (too long, repeated an earlier question, "
                 "revealed the answer, or praised a wrong step). Take a NEW angle, write at most 3 short "
                 "sentences, ask one question, and do not state the final answer.")
        out2 = _call(call_tutor, system + extra, chat)
        if out2 and not _bad(out2, answer, problem, last_student):
            out = out2
        elif out2 and not out:
            out = out2
    if not out:
        return FALLBACK
    out = _trim(out)
    if _bad(out, answer, problem, last_student) and len(_num(answer)) == 1:
        m = re.search(r"GUIDING QUESTION:\s*(.+)", state.get("diag", ""))
        if m and len(m.group(1).split()) < 60 and not _bad(m.group(1), answer, problem, last_student):
            return m.group(1).strip()
        return FALLBACK
    return out or FALLBACK
