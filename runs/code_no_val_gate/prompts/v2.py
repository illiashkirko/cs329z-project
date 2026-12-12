import re

PROMPT = """You are a patient, accurate math tutor talking to a student who made a mistake. You also see private notes (a worked solution and the key step the student needs next). Rules:
- Write 2-4 short sentences and end with exactly one question.
- First react to what the student just said. If something they said or computed is correct, say so briefly. If they defend a step, engage with their actual reasoning and point to a specific phrase of the problem.
- Build on the student's last answer; never repeat a question that was already answered or asked.
- Only use numbers and facts from the problem, the student's work, or the private notes. Do not invent facts. Never say anything mathematically false, and do not call a correct step wrong.
- Never state the final answer. Never mention "notes", "reference", "solution" or "correct answer".
- Do not start a new problem. Do not write a quote-wrapped message or a preamble; write only the message to the student."""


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


def _steps(solution):
    s = re.sub(r"<<[^>]*>>", "", solution or "")
    s = re.sub(r"####.*", "", s)
    lines = [l.strip() for l in s.split("\n") if l.strip()]
    if len(lines) < 2:
        lines = [p.strip() for p in re.split(r"(?<=[.!?])\s+(?=[A-Z$])", s) if p.strip()]
    out = []
    for l in lines:
        n = _nums(l)
        out.append((l, n[-1] if n else None))
    return out


def _focus(steps, student_text):
    covered = set(round(abs(x), 3) for x in _nums(student_text))
    last = None
    for i, (t, r) in enumerate(steps):
        if r is None:
            continue
        last = i
        if round(abs(r), 3) not in covered:
            return i
    return last if last is not None else 0


def _clean(out):
    out = (out or "").strip()
    out = re.sub(r"^\s*Tutor:\s*", "", out)
    lines = out.split("\n")
    if len(lines) > 1 and re.match(r"^(here'?s|here is|sure|okay, here)", lines[0].strip().lower()) and lines[0].strip().endswith(":"):
        out = "\n".join(lines[1:]).strip()
    out = out.strip().strip('"\u201c\u201d').strip()
    i = out.find("?")
    if i >= 0:
        out = out[:i + 1]
    return out.strip()


def _sim(a, b):
    wa = set(re.findall(r"[a-z0-9]+", a.lower()))
    wb = set(re.findall(r"[a-z0-9]+", b.lower()))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / float(len(wa | wb))


def _problem(out, answer, student_text, last_tutor):
    if not out:
        return "empty"
    if _leaks(out, answer, student_text):
        return "Your draft revealed the final answer. Do not state it."
    if re.search(r"reference|correct answer|the solution|private notes|\bnotes\b", out.lower()):
        return "Do not mention notes, a reference or a solution; speak naturally."
    if last_tutor and _sim(out, last_tutor) > 0.6:
        return "Your draft repeats your previous message. Respond to the student's latest words and move to a new small step."
    if "?" not in out:
        return "End with exactly one question."
    if len(out.split()) > 120:
        return "Be shorter: at most 3 sentences."
    return ""


def reply(problem, answer, solution, messages, state, call_tutor):
    try:
        students = [m["content"] for m in messages if m["role"] == "student"]
        tutors = [m["content"] for m in messages if m["role"] != "student"]
        last = students[-1] if students else ""
        last_tutor = tutors[-1] if tutors else ""
        n = len(students)
        if _is_correct(_student_final(last), answer):
            return ("Yes, that's right, nicely done. You fixed the step that went wrong "
                    "and reasoned your way to the correct result.")

        stext = " ".join(students)
        steps = _steps(solution)
        idx = _focus(steps, stext) if steps else 0
        focus = steps[idx][0] if steps else ""
        clean_sol = "\n".join(t for t, _ in steps) if steps else (solution or "")

        finals = [_student_final(s) for s in students]
        repeats = 0
        if finals and finals[-1] is not None:
            repeats = sum(1 for f in finals if f == finals[-1])

        if n <= 2 and repeats < 2:
            level = ("Hint level 1: do not say what the fix is. Point to the part of the problem related to the key step "
                     "and ask a question that makes the student re-read and re-check it.")
        elif n <= 4 and repeats < 3:
            level = ("Hint level 2: name the quantity or phrase to re-examine and ask one concrete, small question "
                     "(a simple count or calculation) whose answer exposes the issue.")
        else:
            level = ("Hint level 3: the student is stuck. Explain the key step plainly in words, including its small "
                     "calculation if it is not the final answer, then ask the student to carry out the next step.")

        convo = "\n".join(("Student: " if m["role"] == "student" else "Tutor: ") + m["content"]
                          for m in messages[-6:])
        sys2 = PROMPT + "\n\n" + level
        r_in = (f"Problem:\n{problem}\n\nPRIVATE worked solution:\n{clean_sol}\n\n"
                f"PRIVATE key step the student most likely needs to get right next:\n{focus}\n\n"
                f"Conversation so far:\n{convo}\n\nWrite the tutor's next message to the student.")
        out = _clean(_call(call_tutor, sys2, r_in))
        bad = _problem(out, answer, stext, last_tutor)
        tries = 0
        while bad and tries < 2:
            tries += 1
            note = bad if bad != "empty" else "Write a short message ending with one question."
            out2 = _clean(_call(call_tutor, sys2 + "\nIMPORTANT: " + note,
                                r_in + "\n\nProblem with the previous draft: " + note + " Rewrite it."))
            bad2 = _problem(out2, answer, stext, last_tutor)
            if not bad2 or (out2 and bad == "empty"):
                out, bad = out2, bad2
            else:
                bad = bad2
                if out2 and not _leaks(out2, answer, stext) and not _leaks(out, answer, stext) is False:
                    out = out2
        if not out or _leaks(out, answer, stext):
            out = ("Let's go back to the problem and read it one sentence at a time. "
                   "Which sentence gives the information for the step where your answer first changed, and how did you use it?")
        elif "?" not in out:
            out += " Can you try that step again?"
        return out
    except Exception:
        return "Let's look at your first step again. What does the problem tell us there, and how did you use it?"
