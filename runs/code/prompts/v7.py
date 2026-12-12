import re

PROMPT = """You are a warm, accurate math tutor talking to a student who made a mistake. You have private notes (correct answer, reference solution, diagnosis). The student cannot see them.
Rules:
- Speak directly to the student ("you"). Write at most 3 short sentences, then end with exactly one concrete question.
- Respond to what the student just said. If they defend a step and it is actually fine (it matches the reference solution), agree briefly and MOVE ON to the real faulty step; do not keep asking about steps that are fine. Never say "however" about a step the student justified correctly.
- Do NOT recap or list what the student did right. At most one short acknowledgement. Make at most one factual claim, and prefer quoting the problem's own words. Fewer claims means fewer mistakes.
- The reference solution is the truth. Never claim anything that contradicts it. Use only numbers from the problem, the student's work or the reference solution; do not invent new quantities or do new calculations of your own.
- Focus on the ONE faulty step (a misreading, a wrong assumption, a wrong operation, a missing quantity or an arithmetic slip). Gently name what the student seems to have assumed or overlooked. Ask the student to compute or explain something that matters, so THEY discover the error. Never ask them to confirm trivial arithmetic, and never put the answer to your question inside the question.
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


def _trim(t):
    sents = re.split(r"(?<=[.!?])\s+", t.strip())
    if len(sents) > 4 and sents[-1].endswith("?"):
        return " ".join(sents[:2] + [sents[-1]])
    return t


def _sim(a, b):
    wa = set(re.findall(r"[a-z0-9$.]+", (a or "").lower()))
    wb = set(re.findall(r"[a-z0-9$.]+", (b or "").lower()))
    return len(wa & wb) / max(1, len(wa | wb))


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


def _skipped(solution, known, k=2):
    sol = re.sub(r"<<.*?>>", "", solution or "").split("####")[0]
    seen = set(round(x, 3) for x in _nums(known))
    out = []
    for ln in re.split(r"\n+|(?<=[.!?])\s+(?=[A-Z])", sol):
        ns = _nums(ln)
        if ln.strip() and any(round(x, 3) not in seen for x in ns):
            out.append(ln.strip()[:220])
        if len(out) >= k:
            break
    return out


def _unsupported(out, allowed_text):
    ok = set(round(x, 2) for x in _nums(allowed_text))
    bad = []
    for x in _nums(out):
        if abs(x) >= 10 and round(x, 2) not in ok and ("%g" % x) not in bad:
            bad.append("%g" % x)
    return bad[:3]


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


def _quote(state, cands, ans, turn):
    used = state.setdefault("quoted", [])
    for ln in cands:
        if ln in used:
            continue
        if ans and any(_same(ans[-1], x) for x in _nums(ln)):
            continue
        used.append(ln)
        state["qturn"] = turn
        return ("Let's compare with one step from a worked solution: \"%s\" Looking at it next to your own work, "
                "which part is different, and why do you think the problem calls for it?" % ln)
    return ""


def reply(problem, answer, solution, messages, state, call_tutor):
    try:
        students = [m["content"] for m in messages if m["role"] == "student"]
        tutors = [m["content"] for m in messages if m["role"] == "tutor"]
        last = students[-1] if students else ""
        first = students[0] if students else ""
        ans = _nums(str(answer))
        fin = _final(last)
        if fin is not None and ans and _same(fin, ans[-1]):
            return "Yes, that's right, nice work. You went back to the step that was off and fixed your reasoning."

        if "diag" not in state:
            extra = ""
            facts = _arith(first)
            if facts:
                extra += "\nVerified by computer: " + "; ".join(facts) + "."
            sk = _skipped(solution, problem + " " + first)
            if sk:
                extra += ("\nFirst reference-solution step(s) whose numbers the student never produced (the likely place the "
                          "student's work departs): " + " | ".join(sk))
            dsys = ("You are an expert math teacher. Use the reference solution to find exactly where a student's attempt goes wrong. "
                    "The reference solution is always right; never contradict it. If a student step matches it, that step is FINE. "
                    "Answer in under 120 words with these labels:\n"
                    "WRONG STEP: the first step where the student departs from the reference solution (quote it), e.g. a misread fact, "
                    "a missing quantity, a wrong operation, or an arithmetic slip.\n"
                    "RIGHT IDEA: what the reference solution does there instead and why, using facts from the problem.\n"
                    "FINE STEPS: the student's steps that are correct.\n"
                    "MISCONCEPTION: one sentence on what the student assumed or overlooked.\n"
                    "QUESTION: one short question about a fact in the problem that helps the student notice the error without giving the answer.")
            din = (f"Problem:\n{problem}\n\nReference solution:\n{solution}\n\nFinal answer: {answer}\n\n"
                   f"Student attempt:\n{first}{extra}")
            state["diag"] = (_call(call_tutor, dsys, [{"role": "user", "content": din}])[:1000] + extra)
        diag = state.get("diag") or "The student's work has an error; find the first step that differs from the reference solution."

        finals = [_final(s) for s in students]
        repeats = sum(1 for f in finals if f is not None and fin is not None and _same(f, fin)) if fin is not None else 0
        turn = len(students)
        lvl = max(turn - 1, repeats - 1, 0)
        stext = " ".join(students)
        cands = _skipped(solution, problem + " " + stext, 4) if lvl >= 1 else []
        can_quote = state.get("qturn", -9) < turn - 1

        if (lvl >= 3 or repeats >= 3) and can_quote:
            q = _quote(state, cands, ans, turn)
            if q:
                return q

        if lvl <= 0:
            hint = ("Hint level 0: do not reveal the fix. Gently say what you think the student assumed or overlooked, point to the "
                    "relevant words of the problem, and ask one targeted question that makes them re-check the faulty step.")
        elif lvl == 1:
            hint = ("Hint level 1: name the specific step or quantity to re-examine, remind them what the problem says about it, "
                    "and ask a small concrete question (a count or one calculation) whose answer exposes the error.")
        else:
            hint = ("Hint level 2: the student is stuck. Plainly explain, in your own words and following the reference solution, how that "
                    "one step should be done and why (not the final answer). Do not say a correct step is wrong. Then ask the student "
                    "to redo just that step and continue.")

        status = ("The student's latest final answer is INCORRECT. Do not praise it." if fin is not None
                  else "The student's latest message gave no clear final answer; judge it from the diagnosis.")
        if cands:
            status += (" Next reference step the student has not reached (true; steer toward it, do not state its final result; "
                       "if the student's current step is fine, agree and move on to this): " + cands[0])
        if repeats >= 2:
            status += (" The student has repeated the same wrong answer %d times and is not convinced. Do NOT repeat earlier hints; "
                       "name the faulty step directly and use a different angle (a concrete check or a small calculation)." % repeats)
        if any(_nums(s) and s.strip()[:60] == last.strip()[:60] for s in students[:-1]):
            status += " The student just repeated an earlier message nearly word for word, so earlier hints did not work: try a clearly different angle."
        low = last.lower()
        if "don't see" in low or "do not see" in low or "which step" in low or "don't understand" in low or "confused" in low:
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

        allowed = problem + " " + solution + " " + " ".join(m["content"] for m in messages) + " " + diag
        out = _trim(_clean(_call(call_tutor, system, chat)))
        issues = []
        if out:
            issues = _arith(out)
            uns = _unsupported(out, allowed)
            if uns:
                issues.append("you used numbers (%s) that are not in the problem or the student's work" % ", ".join(uns))
            if any(_sim(out, p) > 0.6 for p in tutors[-4:]):
                issues.append("it nearly repeats an earlier tutor message; take a clearly different approach")
        if _bad(out, answer, stext) or len(out.split()) > 110 or issues:
            note = ("\n\nIMPORTANT: keep it under 60 words, speak to 'you', do not recap the student's work, do not state the final answer, "
                    "and do not mention secret notes. Use only numbers from the problem, the student's work or the reference solution; "
                    "do not make claims that contradict the reference solution.")
            if issues:
                note += " Your previous draft had a problem: " + "; ".join(issues) + "."
            out2 = _trim(_clean(_call(call_tutor, system + note, chat)))
            if out2 and not _bad(out2, answer, stext) and not any(_sim(out2, p) > 0.6 for p in tutors[-4:]):
                out = out2
            elif _bad(out, answer, stext) or any(_sim(out, p) > 0.6 for p in tutors[-4:]):
                out = ""
                if can_quote:
                    out = _quote(state, cands or _skipped(solution, problem + " " + stext, 4), ans, turn)
        if not out:
            q = re.search(r"QUESTION:\s*(.+)", diag)
            qt = q.group(1).strip().split("\n")[0] if q else ""
            if qt and "?" in qt and not _bad(qt, answer, stext) and qt not in tutors:
                out = "Let's slow down and check one step. " + qt
            else:
                out = ("Let's check one step at a time. Which sentence of the problem did you use for your first step, "
                       "and does your step match exactly what it says?")
        return out
    except Exception:
        return "Let's look at your first step again. What does the problem tell us there, and how did you use it?"
