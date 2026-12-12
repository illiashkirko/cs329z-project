import re

PROMPT = """You are a patient, accurate math tutor talking directly to a student ("you") who made a mistake. You also see private information (a worked solution, the next key step, values in the student's work that look wrong). Rules:
- Write at most 3 short sentences (under 50 words) and end with exactly one question. Ask about ONE small thing only.
- First react to what the student just said. If they asked a question or are confused, answer it directly first. If they answered your last question correctly, say so briefly and move to the NEXT small step.
- Do not re-ask a calculation the student already did correctly. If the student says they already did something, accept it and move on to a different quantity or phrase.
- Only call a step wrong if the private information shows it is. Never agree with or praise a value flagged as suspicious.
- Point to the exact phrase of the problem or the exact quantity where the student's setup differs from the correct work. Do not invent what a phrase means; rely on the private solution.
- Use only numbers from the problem, the student's work, or the private information. Never say anything mathematically false.
- Never state the final answer. Never use the words "private", "notes", "reference", "solution", "key step" or "correct answer". Never talk about "the student"; say "you".
- Do not start a new problem. No quotation marks around the message, no preamble; write only the message."""


def _nums(text):
    out = []
    for t in re.findall(r"-?\d[\d,]*\.?\d*", text or ""):
        try:
            out.append(float(t.replace(",", "").rstrip(".")))
        except Exception:
            pass
    return out


def _student_final(msg):
    i = msg.lower().rfind("final answer")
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
    if x in _nums(student_text) or x not in _nums(reply):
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
    return [(l, (_nums(l) or [None])[-1]) for l in lines]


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
    sents = re.split(r"(?<=[.!?])\s+", out.replace("\n", " "))
    if len(sents) > 3:
        out = " ".join(sents[-3:])
    return out.strip()


def _sim(a, b):
    wa = set(re.findall(r"[a-z0-9]+", a.lower()))
    wb = set(re.findall(r"[a-z0-9]+", b.lower()))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / float(len(wa | wb))


def _fmt(x):
    return str(int(x)) if x == int(x) else str(x)


def _unknown(text, allowed):
    return [x for x in _nums(text)
            if not (x == int(x) and abs(x) <= 12) and not any(abs(abs(x) - a) < 1e-6 for a in allowed)]


def _last_q(t):
    sents = re.split(r"(?<=[.!?])\s+", (t or "").strip())
    for s in reversed(sents):
        if "?" in s:
            return s
    return ""


def _problem(out, answer, stext, tutors, allowed):
    if not out:
        return "empty"
    if _leaks(out, answer, stext):
        return "Your draft revealed the final answer. Do not state it."
    low = out.lower()
    if re.search(r"reference|correct answer|the solution|private|\bnotes\b|key step|worked solution", low):
        return "Do not mention notes, private information, key steps or a solution; speak naturally."
    if re.search(r"\bthe student\b|\bthe student's\b", low):
        return "Speak directly to the student as 'you', never say 'the student'."
    q = _last_q(out)
    for t in tutors:
        if _sim(out, t) > 0.55 or (q and _sim(q, _last_q(t)) > 0.7):
            return "Your draft repeats an earlier tutor message or question. Respond to the student's latest words and ask about a different, new small thing."
    if "?" not in out:
        return "End with exactly one question."
    if len(out.split()) > 80:
        return "Be shorter: at most 3 short sentences."
    unk = _unknown(out, allowed)
    if unk:
        return "Your draft used numbers not in the problem or the work (" + ", ".join(_fmt(u) for u in unk[:4]) + "). Use only given numbers."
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
        focus = steps[_focus(steps, stext)][0] if steps else ""
        clean_sol = "\n".join(t for t, _ in steps) if steps else (solution or "")
        ref = set(abs(v) for v in _nums(problem + " " + (solution or "")))
        allowed = ref | set(abs(v) for v in _nums(stext))

        sus = []
        for x in _nums(students[0] if students else ""):
            if not any(abs(abs(x) - a) < 1e-6 for a in ref) and _fmt(x) not in sus and not (x == int(x) and abs(x) <= 12):
                sus.append(_fmt(x))
        flags = ("Values in the student's first attempt that do not appear in the correct work (likely from the faulty step): "
                 + ", ".join(sus[:6]) + ".") if sus else "none"

        finals = [_student_final(s) for s in students]
        repeats = sum(1 for f in finals if f == finals[-1]) if finals and finals[-1] is not None else 0
        stuck = repeats >= 2 or bool(re.search(r"already|still|i don't see|why would|are you sure", last.lower()))

        if n <= 1:
            level = ("Hint level 1: do not say what the fix is. Point to the phrase of the problem related to the next key step "
                     "and ask a question that makes the student re-read and re-check it.")
        elif n <= 3 and repeats < 2:
            level = ("Hint level 2: name the exact quantity or phrase to re-examine and ask one concrete, small question "
                     "(a simple count or one calculation) whose answer exposes the issue.")
        else:
            level = ("Hint level 3: the student is stuck or repeating the same answer. Acknowledge that their arithmetic is consistent, "
                     "then plainly say in words what the problem's wording requires at the key step (with its small calculation, "
                     "but not the final answer) and ask the student to carry out that one calculation.")
        if stuck and n > 1:
            level += (" The student is defending or repeating their work: do not ask them to redo a calculation they already did. "
                      "Name the single quantity or phrase where their setup differs from the correct work and ask about it.")

        convo = "\n".join(("Student: " if m["role"] == "student" else "Tutor: ") + m["content"]
                          for m in messages[-6:])
        sys2 = PROMPT + "\n\n" + level
        r_in = (f"Problem:\n{problem}\n\nPRIVATE worked solution:\n{clean_sol}\n\n"
                f"PRIVATE next key step:\n{focus}\n\n"
                f"PRIVATE flags:\n{flags}\n\n"
                f"Your previous question (do not repeat it):\n{last_tutor[-300:] or 'none'}\n\n"
                f"Conversation so far:\n{convo}\n\nWrite the tutor's next message to the student.")
        out = _clean(_call(call_tutor, sys2, r_in))
        bad = _problem(out, answer, stext, tutors, allowed)
        tries = 0
        while bad and tries < 2:
            tries += 1
            note = bad if bad != "empty" else "Write a short message ending with one question."
            out2 = _clean(_call(call_tutor, sys2 + "\nIMPORTANT: " + note,
                                r_in + "\n\nProblem with the previous draft: " + note + " Rewrite it."))
            if out2 and not _leaks(out2, answer, stext):
                out = out2
                bad = _problem(out2, answer, stext, tutors, allowed)
        if not out or _leaks(out, answer, stext):
            out = ("Let's go back to the problem and read it one sentence at a time. "
                   "Which sentence gives the information for the step where your answer first changed, and how did you use it?")
        elif "?" not in out:
            out += " Can you try that step again?"
        return out
    except Exception:
        return "Let's look at your first step again. What does the problem tell us there, and how did you use it?"
