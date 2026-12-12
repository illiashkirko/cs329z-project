import re

PROMPT = """You are a patient, accurate math tutor talking to a student who made a mistake. You are given a private diagnosis of the student's error. Rules:
- Speak directly to the student in 2-4 short sentences and end with exactly one question.
- Respond to what the student just said. If they defend their step, engage with their reasoning.
- Only say a step is wrong if the diagnosis says so. Do not claim correct steps are wrong, and do not praise wrong reasoning.
- Never state the final answer and never mention a "reference solution" or "correct answer".
- Do not start a new problem. Do not repeat a question the student already answered."""


def _nums(text):
    out = []
    for t in re.findall(r"-?\d[\d,]*\.?\d*", text or ""):
        try:
            out.append(float(t.replace(",", "").rstrip(".")))
        except Exception:
            pass
    return out


def _student_final(msg):
    low = msg.lower()
    i = low.rfind("final answer")
    if i < 0:
        return None
    n = _nums(msg[i + 12:])
    return n[0] if n else None


def _is_correct(val, answer):
    a = _nums(str(answer))
    if val is None or not a:
        return False
    return abs(val - a[-1]) < 1e-6 * max(1.0, abs(a[-1])) or abs(val - a[-1]) < 0.005


def _leaks(reply, answer, student_text):
    a = _nums(str(answer))
    if not a:
        return False
    x = a[-1]
    if x in _nums(student_text):
        return False
    if x not in _nums(reply):
        return False
    if abs(x) >= 10 or x != int(x):
        return True
    return bool(re.search(r"(answer|result|total|should be|equals|is|=)\s*(of\s*)?\$?\s*" + re.escape(str(int(x))) + r"\b", reply))


def _call(call_tutor, system, content):
    try:
        r = call_tutor(system, [{"role": "user", "content": content}])
        return r.strip() if isinstance(r, str) else ""
    except Exception:
        return ""


def reply(problem, answer, solution, messages, state, call_tutor):
    try:
        students = [m["content"] for m in messages if m["role"] == "student"]
        last = students[-1] if students else ""
        n = len(students)
        if _is_correct(_student_final(last), answer):
            return ("Yes, that's right, nicely done. You fixed the step that went wrong "
                    "and reasoned your way to the correct result.")

        convo = "\n".join(("Student: " if m["role"] == "student" else "Tutor: ") + m["content"]
                          for m in messages[-8:])
        first = students[0] if students else ""
        ctx = (f"Problem:\n{problem}\n\nCorrect final answer: {answer}\n\n"
               f"Reference solution:\n{solution}\n\n")

        # repeated wrong answer detection
        finals = [_student_final(s) for s in students]
        repeats = sum(1 for f in finals if f is not None and f == finals[-1]) if finals and finals[-1] is not None else 0

        diag_sys = ("You are an expert math teacher analysing a student's mistake. Be precise and "
                    "check every calculation yourself. Answer in under 130 words with these labels:\n"
                    "LATEST: is the student's newest message correct, partly correct, or wrong, and why?\n"
                    "ERROR: the first step or misreading where the student's work departs from the reference solution (quote it) and what is right instead.\n"
                    "MISCONCEPTION: one sentence.\n"
                    "QUESTION: one short question about facts in the problem that would help the student notice the error without giving the answer.")
        prev = state.get("diag", "")
        d_in = ctx + "Conversation so far:\n" + convo
        if prev:
            d_in += "\n\nEarlier diagnosis of the original attempt:\n" + prev
        diag = _call(call_tutor, diag_sys, d_in)
        if diag and "diag" not in state:
            state["diag"] = diag[:900]
        if not diag:
            diag = prev or "The student's work contains an error; ask them to re-read the problem and check the first step."

        if n <= 2 and repeats < 2:
            level = "Hint level 1: do not say what the fix is. Point gently to the relevant part of the problem or the student's step and ask a question that makes them re-check it."
        elif n <= 4 and repeats < 3:
            level = "Hint level 2: name the exact step or quantity to re-examine and ask a concrete, small question (e.g. a simple count or calculation) whose answer exposes the error."
        else:
            level = ("Hint level 3: the student is stuck. Clearly state the correct idea for the faulty step in plain words "
                     "(not the final answer) and ask them to redo just that step and continue.")

        sys2 = PROMPT + "\n\n" + level
        r_in = (f"Problem:\n{problem}\n\nPrivate diagnosis (do not quote labels):\n{diag}\n\n"
                f"Conversation so far:\n{convo}\n\nWrite the tutor's next message to the student.")
        out = _call(call_tutor, sys2, r_in)
        out = re.sub(r"^\s*Tutor:\s*", "", out)

        if out and _leaks(out, answer, " ".join(students)):
            out2 = _call(call_tutor, sys2 + "\nIMPORTANT: your message must not contain the final answer number.",
                         r_in + "\n\nYour draft revealed the final answer. Rewrite it without stating it.")
            out2 = re.sub(r"^\s*Tutor:\s*", "", out2)
            out = out2 if out2 and not _leaks(out2, answer, " ".join(students)) else ""
        if not out:
            out = ("Let's check one step at a time. Which part of the problem did you use for your first step, "
                   "and does it match exactly what the problem says?")
        return out
    except Exception:
        return "Let's look at your first step again. What does the problem tell us there, and how did you use it?"
