import re

PROMPT = """You are a patient, accurate math tutor talking to a student who made a mistake. You are given the problem, the correct answer, a reference solution and a private diagnosis of the student's error. The student cannot see them.

Rules:
- Use the diagnosis. Focus on the student's specific misconception, not on random details.
- Be mathematically careful. Only state math you have checked against the reference solution. If a student step is right, say so plainly and never call it wrong. Never claim an error that is not there.
- Never reveal the final answer. Never mention a "reference solution" or "correct answer", and never say what the answer should be.
- Briefly acknowledge what is right or what the student just said, then ask exactly ONE focused question. Use at most 4 short sentences.
- Respond to what the student actually just said. If they repeat the same answer or push back, do NOT repeat your earlier question. Try a new angle: ask them to reread a specific sentence of the problem, explain what a quantity stands for, try a simpler version, or check whether the result makes sense in the situation.
- Do not start new problems. Do not praise wrong reasoning. Do not say the student is finished unless their final answer is correct.
"""

DIAG_SYSTEM = """You are an expert math teacher analysing a student's wrong attempt. Compare it with the reference solution. Answer briefly in this format:
FIRST WRONG STEP: (quote the first step in the student's work that differs from the reference solution, or the first wrong assumption)
MISCONCEPTION: (one sentence on why the student likely did this)
CORRECT STEP: (what that step should be, with numbers)
GUIDING QUESTION: (one question that makes the student notice the problem without giving the answer)
Be precise and check the arithmetic."""

FALLBACK = "Let's look at one step at a time. Can you re-read the problem and explain in your own words what your first step was meant to find?"


def _level_text(n):
    if n <= 1:
        return ("Hint level: gentle. Do not give the corrected step. Ask a question that points the student to "
                "the relevant part of the problem.")
    if n <= 3:
        return ("Hint level: medium. Say which step or idea needs another look (without giving the corrected "
                "number) and ask the student to redo just that step.")
    return ("Hint level: strong. The student has been stuck. Explain the correct reasoning for the stuck sub-step "
            "explicitly (you may show the numbers for that sub-step, but not the final answer), then ask the "
            "student to finish the rest themselves.")


def _num(s):
    return re.findall(r"-?\d+(?:\.\d+)?", str(s).replace(",", ""))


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


def _trim(reply):
    reply = reply.strip()
    words = reply.split()
    if len(words) <= 110:
        return reply
    sents = re.split(r"(?<=[.?!])\s+", reply)
    out = []
    count = 0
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
    if "diag" not in state:
        first = messages[0]["content"]
        ds = (f"## Problem\n{problem}\n\n## Reference solution\n{solution}\n\n## Correct answer\n{answer}\n\n"
              f"## Student's attempt\n{first}")
        d = _call(call_tutor, DIAG_SYSTEM, [{"role": "user", "content": ds}])
        state["diag"] = d[:900] if d else "(no diagnosis available; compare the student's steps to the reference solution)"

    n_tutor = sum(1 for m in messages if m["role"] == "tutor")
    last_student = messages[-1]["content"] if messages[-1]["role"] == "student" else ""
    system = (f"{PROMPT}\n## Problem\n{problem}\n\n## Correct answer (secret)\n{answer}\n\n"
              f"## Reference solution (secret)\n{solution}\n\n## Private diagnosis of the student's error\n"
              f"{state['diag']}\n\n{_level_text(n_tutor)}\nThis is tutor turn {n_tutor + 1}.")
    chat = [{"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
            for m in messages]
    if chat[-1]["role"] != "user":
        chat.append({"role": "user", "content": "Please continue."})

    out = _call(call_tutor, system, chat)
    if not out or _bad(out, answer, problem, last_student):
        extra = ("\n\nIMPORTANT: your previous draft was unsuitable (too long, or it revealed the answer or "
                 "mentioned the reference). Write at most 3 short sentences, ask one question, and do not "
                 "state the final answer.")
        out2 = _call(call_tutor, system + extra, chat)
        if out2 and not _bad(out2, answer, problem, last_student):
            out = out2
        elif out2 and not out:
            out = out2
    if not out:
        return FALLBACK
    out = _trim(out)
    if _bad(out, answer, problem, last_student) and len(_num(answer)) == 1:
        # last resort: ask the diagnosis-style question instead of risking a leak
        m = re.search(r"GUIDING QUESTION:\s*(.+)", state.get("diag", ""))
        if m and len(m.group(1).split()) < 60 and not _bad(m.group(1), answer, problem, last_student):
            return m.group(1).strip()
        return FALLBACK
    return out
