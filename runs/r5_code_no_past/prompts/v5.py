import re

PROMPT = """You are a patient, accurate math tutor talking to a student whose answer is wrong. You are given the problem, the correct answer, a reference solution and a private diagnosis of the student's error. The student cannot see them.

Rules:
- Aim at the specific misconception in the diagnosis. Check every claim you make against the reference solution; the diagnosis may contain mistakes, so trust the reference solution over it.
- If the student's final answer is not the correct one, never say it (or the step that produced it) is correct, right or good. You may praise a step only if it truly matches the reference solution. Never call a correct step wrong.
- Do NOT summarise or repeat the student's work back to them and do not start with "You correctly...". Start directly with at most one short acknowledgement, then name the step or idea that needs another look.
- Never reveal the final answer. Never mention a "reference solution" or "correct answer".
- Ask exactly ONE short, concrete question that makes the student do a small piece of work (compute something, say what a quantity means, compare two quantities, test the result in the story). Use at most 4 short sentences.
- Respond to what the student just said. If they repeat the same answer or push back, never repeat an earlier question; change angle (a simpler version of the problem, a concrete example with small numbers, what a number stands for, whether the result is sensible). If the student is right to push back, admit it.
- Do not start new problems. Do not say the student is finished unless their final answer is correct.
"""

DIAG_SYSTEM = """You are an expert math teacher analysing a student's wrong attempt. Go through the student's work line by line and compare each line with the reference solution, re-checking all arithmetic yourself. Lines that are correct must not be blamed. Answer briefly in this format:
FIRST WRONG STEP: (quote the first line of the student's work whose reasoning or number is really wrong)
MISCONCEPTION: (one sentence on why the student likely did this)
CORRECT STEP: (what that step should be, with numbers, taken from the reference solution)
GUIDING QUESTION: (one question that makes the student notice the problem without giving the final answer)"""

FALLBACK = "Let's look at one step at a time. Can you re-read the problem and explain in your own words what your first step was meant to find?"


def _level_text(n, stuck):
    if stuck >= 2 or n >= 5:
        return ("Hint level: explicit. The student is stuck on the same answer. Say plainly that the answer is not "
                "right yet, name the exact step that does not match the problem and explain in one or two sentences "
                "why, showing the correct reasoning and numbers for that sub-step (but NOT the final answer). "
                "Then ask the student to redo the remaining calculation.")
    if stuck >= 1 or n >= 2:
        return ("Hint level: medium. Say plainly that the answer is not right yet and which step or idea needs "
                "another look (quote it), without giving the corrected number. Ask the student to redo just that step.")
    return ("Hint level: gentle. Do not give the corrected step. Ask a question that points the student to the "
            "relevant part of the problem or to the quantity in the suspicious step.")


def _num(s):
    return re.findall(r"-?\d+(?:\.\d+)?", str(s).replace(",", ""))


def _final_val(text):
    m = re.findall(r"final answer:?\s*([^\n]*)", text, re.I)
    if not m:
        return None
    nums = _num(m[-1])
    return nums[-1] if nums else None


def _same(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-9
    except Exception:
        return False


def _words(s):
    return set(re.findall(r"[a-z0-9']+", s.lower()))


def _pat(n):
    return r"(?<![\d.])" + re.escape(n) + r"(?!\d|\.\d)"


def _issues(out, answer, problem, last_student, prev_tutor, wrong_val):
    low = out.lower()
    iss = []
    if "reference solution" in low or "correct answer" in low or "the answer is" in low:
        iss.append("it mentioned the reference/answer")
    if len(out.split()) > 110:
        iss.append("it was too long")
    nums = _num(answer)
    if len(nums) == 1:
        ctx = (problem + " " + last_student).replace(",", "")
        if not re.search(_pat(nums[0]), ctx) and re.search(_pat(nums[0]), out.replace(",", "")):
            iss.append("it revealed the final answer")
    if prev_tutor:
        a, b = _words(out), _words(prev_tutor)
        if a and b and len(a & b) / float(len(a | b)) > 0.55:
            iss.append("it repeated your previous message; use a completely different angle")
    if wrong_val is not None:
        for s in re.split(r"(?<=[.?!])\s+", out.replace(",", "")):
            if re.search(_pat(wrong_val), s) and re.search(r"correct|right|good|agree|exactly|well done", s, re.I) \
                    and not re.search(r"not|n't|incorrect|wrong", s, re.I):
                iss.append("it praised the student's wrong result as correct")
                break
    return iss


def _trim(reply):
    reply = reply.strip().lstrip("*# ").strip()
    reply = re.sub(r"^(tutor|assistant):\s*", "", reply, flags=re.I)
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
    if "diag" not in state:
        first = messages[0]["content"]
        ds = (f"## Problem\n{problem}\n\n## Reference solution\n{solution}\n\n## Correct answer\n{answer}\n\n"
              f"## Student's attempt\n{first}")
        d = _call(call_tutor, DIAG_SYSTEM, [{"role": "user", "content": ds}])
        state["diag"] = d[:900] if d else "(no diagnosis available; compare the student's steps to the reference solution)"

    n_tutor = sum(1 for m in messages if m["role"] == "tutor")
    student_msgs = [m["content"] for m in messages if m["role"] == "student"]
    last_student = messages[-1]["content"] if messages[-1]["role"] == "student" else ""
    prev_tutor = ""
    for m in reversed(messages):
        if m["role"] == "tutor":
            prev_tutor = m["content"]
            break

    vals = [_final_val(s) for s in student_msgs]
    stuck = 0
    if vals and vals[-1] is not None:
        for v in reversed(vals[:-1]):
            if v is not None and _same(v, vals[-1]):
                stuck += 1
            else:
                break
    anums = _num(answer)
    wrong_val = None
    if vals and vals[-1] is not None and not (anums and _same(vals[-1], anums[-1])):
        wrong_val = vals[-1]

    system = (f"{PROMPT}\n## Problem\n{problem}\n\n## Correct answer (secret)\n{answer}\n\n"
              f"## Reference solution (secret)\n{solution}\n\n## Private diagnosis of the student's error\n"
              f"{state['diag']}\n\n{_level_text(n_tutor, stuck)}\nThis is tutor turn {n_tutor + 1}.")
    chat = [{"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
            for m in messages]
    if chat[-1]["role"] != "user":
        chat.append({"role": "user", "content": "Please continue."})

    out = _call(call_tutor, system, chat)
    iss = _issues(out, answer, problem, last_student, prev_tutor, wrong_val) if out else ["it was empty"]
    if iss:
        extra = ("\n\nIMPORTANT: your previous draft was unsuitable because " + "; ".join(iss) +
                 ". Write at most 3 short sentences, do not restate the student's work, ask one question, "
                 "and do not state the final answer.")
        out2 = _call(call_tutor, system + extra, chat)
        if out2:
            iss2 = _issues(out2, answer, problem, last_student, prev_tutor, wrong_val)
            if len(iss2) < len(iss) or not out:
                out, iss = out2, iss2
    if not out:
        return FALLBACK
    out = _trim(out)
    if len(anums) == 1:
        ctx = (problem + " " + last_student).replace(",", "")
        if not re.search(_pat(anums[0]), ctx) and re.search(_pat(anums[0]), out.replace(",", "")):
            m = re.search(r"GUIDING QUESTION:\**\s*(.+)", state.get("diag", ""))
            if m:
                q = m.group(1).strip()
                if len(q.split()) < 60 and not re.search(_pat(anums[0]), q.replace(",", "")):
                    return q
            return FALLBACK
    if "reference solution" in out.lower() or "correct answer" in out.lower():
        return FALLBACK
    return out
