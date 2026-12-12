"""End-to-end tests of the pipeline with a fake LLM (no API calls)."""

import json

import pytest

from src import (analysis, budgets, code_level, combined, config, conversation, demo, demo_step,
                 heldout, llm, loop)

REAL_CHAT = llm.chat  # the env fixture replaces llm.chat with a fake

SCENARIOS = [
    {"id": str(i), "qid": str(i), "problem": f"Problem number {i}?", "answer": 10.0 + i,
     "answer_text": "Reference solution.", "incorrect_solution": "My work.", "wrong_answer": 1.0,
     "misconception": "adds instead of subtracts", "profile": "A 7th grade student."}
    for i in range(4)
]
ANSWERS = {s["problem"]: s["answer"] for s in SCENARIOS}

# A code tutor that drafts a message, then checks it with a second call.
GOOD_CODE = """import re

PROMPT = "IMPROVED code tutor. Ask one guiding question."


def reply(problem, answer, solution, messages, state, call_tutor):
    system = PROMPT + "\\n\\n## Problem\\n" + problem + "\\n\\n## Correct answer\\n" + answer
    chat = [{"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
            for m in messages]
    draft = call_tutor(system, chat)
    state["turns"] = state.get("turns", 0) + 1
    check = call_tutor(system + "\\n\\nCheck this draft: " + draft, chat)
    return draft or check
"""


class FakeLLM:
    def __init__(self):
        self.calls = 0
        self.improver_calls = 0
        self.improver_prompts = []
        # 2 changes from the defaults; a list of dicts is replied one per call
        from src import constrained
        self.settings = dict(constrained.load_settings()["default"], praise="neutral",
                             examples="simpler_numbers")
        self.code = GOOD_CODE  # a list of strings is replied one per call
        # combined mode's design: None builds a valid one from the current prompt; a list is
        # replied one per call
        self.design = None
        self.design_prompts = []
        self.models = set()  # every model called

    def __call__(self, model, messages, temperature, usage=None, seed=None, json_mode=False):
        self.calls += 1
        self.models.add(model)
        if usage is not None:
            for key, value in {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.001}.items():
                usage[key] = usage.get(key, 0) + value
        first = messages[0]["content"]
        if "role-playing a student" in first:  # student: solves on the 2nd reply
            n_replies = sum(m["role"] == "assistant" for m in messages)
            if n_replies < 2:
                return "Hmm, I still think I'm right.\nFinal answer: 1"
            answer = next(a for p, a in ANSWERS.items() if p in first)
            return f"Oh, I see it now!\nFinal answer: {answer:g}"
        if messages[0]["role"] == "system" and "## Correct answer" in first:  # tutor: tells the judge whether it runs an improved prompt
            improved = "IMPROVED" in first or "Stay neutral" in first
            return f"[{'IMPROVED' if improved else 'base'}] What did you do first?"
        if first.startswith("You are an expert in math education"):  # judge
            s = 4 if "IMPROVED" in first else 3
            return json.dumps({d: s for d in config.RUBRIC_DIMS} | {"comment": "ok"})
        if first.startswith("You are designing settings for an AI math tutor"):
            self.design_prompts.append(first)
            design = self.design.pop(0) if isinstance(self.design, list) else self.design
            if design is None:
                current = first.split("<current_prompt>\n")[1].split("\n</current_prompt>")[0]
                design = {"template": "{opening} " + current + " {tone} {hints}", "settings": {
                    "opening": {"about": "tried by v1", "values": {"keep": "", "warm": "Greet the student."}},
                    "tone": {"about": "tried by v1", "values": {"keep": "", "neutral": "Stay neutral."}},
                    "hints": {"about": "tried by v2", "values": {"keep": "", "graded": "Give graded hints."}}}}
            return f"<analysis>Split the changes.</analysis>\n<design>{json.dumps(design)}</design>"
        if first.startswith("You are improving"):
            self.improver_prompts.append(first)
        if first.startswith("You are improving the code of an AI math tutor"):
            code = self.code.pop(0) if isinstance(self.code, list) else self.code
            return f"<analysis>The tutor needs a check.</analysis>\n<code>\n{code}\n</code>"
        if first.startswith("You are improving an AI math tutor by choosing its settings"):
            settings = self.settings.pop(0) if isinstance(self.settings, list) else self.settings
            return f"<analysis>Messages too short.</analysis>\n<settings>{json.dumps(settings)}</settings>"
        if first.startswith("You are improving"):
            self.improver_calls += 1
            return f"<analysis>Too few questions.</analysis>\n<prompt>IMPROVED prompt {self.improver_calls}</prompt>"
        raise AssertionError(f"unexpected prompt: {first[:80]}")


@pytest.fixture(autouse=True)
def no_real_calls(monkeypatch):
    """Any real API call in a test raises instead of spending money."""
    monkeypatch.setattr(llm, "_blocked", True)


@pytest.fixture
def env(tmp_path, monkeypatch):
    splits = tmp_path / "splits"
    splits.mkdir()
    for name in ["opt", "val", "heldout", config.VAL_SPLIT]:
        (splits / f"{name}.jsonl").write_text("".join(json.dumps(s) + "\n" for s in SCENARIOS))
    monkeypatch.setattr(config, "SPLITS_DIR", splits)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-key")  # check_ready() needs one; no real calls
    fake = FakeLLM()
    monkeypatch.setattr(llm, "chat", fake)
    return tmp_path / "run", fake


def test_loop_accepts_rejects_and_resumes(env):
    run_dir, fake = env
    history = loop.run(run_dir, n_steps=2)

    assert [h["accepted"] for h in history] == [True, True, False]  # 3 -> 4, then 4 is not > 4
    assert history[1]["val"] == 4 and history[0]["val"] == 3
    rec = json.loads((run_dir / "iter0_val.jsonl").read_text().splitlines()[0])
    assert rec["success"] and rec["n_turns"] == 2 and rec["overall"] == 3
    assert set(rec["tokens"]) == {"tutor", "student", "judge"}
    assert (run_dir / "prompts" / "v2.txt").read_text().strip() == "IMPROVED prompt 2"
    assert "None yet." in fake.improver_prompts[0]
    assert "v1 (kept; optimization score overall 4.00 (" in fake.improver_prompts[1]
    assert "<past_prompt>\nIMPROVED prompt 1" in fake.improver_prompts[1]
    assert (run_dir / "iter1_cand_opt.jsonl").exists()

    calls = fake.calls
    loop.run(run_dir, n_steps=2)  # resume: everything is reused
    assert fake.calls == calls


def test_judge_parse_failure_is_excluded(env, monkeypatch):
    from src.evaluate import judge

    monkeypatch.setattr(llm, "chat", lambda *args, **kwargs: "not json at all")
    rec = {"messages": [{"role": "student", "content": "hi"}], "success": False, "n_turns": 10,
           "tokens": {}}
    judge(SCENARIOS[0], rec)
    assert rec["scores"] is None and rec["overall"] is None


def test_budget_stop_counts_other_processes(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setattr(config, "LEDGER_PATH", ledger)
    monkeypatch.setattr(llm, "_spent", 0.0)
    monkeypatch.setattr(llm, "_ledger_pos", 0)
    monkeypatch.setattr(llm, "_blocked", False)
    monkeypatch.setenv("CS329Z_BUDGET_USD", "5")
    # Lines written by other runs since this process started, the last one half-written.
    ledger.write_text('{"cost_usd": 3.0}\n{"cost_usd": 1.5}\n{"cost_us')
    with llm._ledger_lock:
        assert llm._ledger_total() == 4.5
    with open(ledger, "a") as f:
        f.write('d": 0.5}\n')
    with pytest.raises(llm.BudgetExceeded, match="Spent \\$5.00"):
        llm.chat("any/model", [{"role": "user", "content": "hi"}], 0.0)


def test_tutor_provider_is_pinned():
    pinned = {"order": ["DeepInfra"], "allow_fallbacks": False}
    assert llm.provider(config.TUTOR_MODEL) == pinned
    assert llm.provider(config.STUDENT_MODEL) == {"ignore": config.PROVIDER_IGNORE}


@pytest.mark.parametrize("prompt", ["prompts/prompt_only/tutor_v0.txt", "prompts/code/tutor_v0.py"])
def test_evaluate_a_prompt_or_code_tutor(env, monkeypatch, tmp_path, prompt):
    run_dir, fake = env
    from src import evaluate
    out = tmp_path / "out.jsonl"
    monkeypatch.setattr("sys.argv", ["evaluate", "--prompt", str(config.ROOT / prompt), "--split", "heldout",
                                     "--out", str(out), "--eval-judge"])
    evaluate.main()
    assert fake.models == {config.TUTOR_MODEL, config.STUDENT_MODEL, config.EVAL_JUDGE_MODEL}
    assert len(out.read_text().splitlines()) == len(SCENARIOS)


def test_constrained_loop_and_final_comparison(env, monkeypatch):
    run_dir, fake = env
    loop.run(run_dir, n_steps=2)
    constrained_dir = run_dir.parent / "constrained"
    history = loop.run(constrained_dir, n_steps=1, mode="constrained")

    assert [h["accepted"] for h in history] == [True, True]  # default 3 -> neutral praise 4
    assert json.loads((constrained_dir / "prompts" / "v1.json").read_text()) == fake.settings
    assert "Stay neutral" in (constrained_dir / "prompts" / "v1.txt").read_text()

    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    monkeypatch.setattr("sys.argv", ["heldout", "--runs", run_dir.name, constrained_dir.name])
    heldout.main()
    summary = (run_dir.parent / "final" / "summary.md").read_text()
    for name in ["no tutor", "original prompt", f"{run_dir.name} best within 5 steps (v1)",
                 "constrained best within 5 steps (v1)", f"constrained best within ${config.MONEY_BUDGET:.2f} (v1)"]:
        assert f"| {name} |" in summary, name


def test_invalid_settings_rejected(env):
    run_dir, fake = env
    fake.settings = dict(fake.settings, praise="extreme")
    with pytest.raises(ValueError, match="invalid settings"):
        loop.run(run_dir, n_steps=1, mode="constrained")


def test_no_tutor_baseline(env):
    from src.conversation import run_conversation

    rec = run_conversation(None, SCENARIOS[0])
    tutor_messages = [m["content"] for m in rec["messages"] if m["role"] == "tutor"]
    assert tutor_messages == [config.NO_TUTOR_MESSAGE] * 2 and rec["success"]


def test_invalid_settings_get_one_retry(env):
    run_dir, fake = env
    fake.settings = [dict(fake.settings, praise="extreme"), dict(fake.settings)]
    loop.run(run_dir, n_steps=1, mode="constrained")
    assert (run_dir / "improver_iter1_retry.txt").exists()
    v1 = json.loads((run_dir / "prompts" / "v1.json").read_text())
    assert v1["praise"] == "neutral" and v1["question_style"] == "none"


def test_any_number_of_setting_changes_allowed(env):
    run_dir, fake = env
    from src import constrained
    options = constrained.load_settings()["options"]
    fake.settings = {name: list(values)[-1] for name, values in options.items()}  # all 5 changed
    loop.run(run_dir, n_steps=1, mode="constrained")
    assert not (run_dir / "improver_iter1_retry.txt").exists()
    assert json.loads((run_dir / "prompts" / "v1.json").read_text()) == fake.settings


def test_constrained_defaults_match_original_prompt():
    from src import constrained
    default = constrained.to_prompt(constrained.load_settings()["default"])
    assert default == config.fill_prompt("prompt_only/tutor_v0.txt")


def test_unchanged_settings_rejected_after_retry(env):
    run_dir, fake = env
    from src import constrained
    fake.settings = constrained.load_settings()["default"]
    with pytest.raises(ValueError, match="changes no settings"):
        loop.run(run_dir, n_steps=1, mode="constrained")


def test_constrained_sees_past_proposals_and_cannot_repeat_them(env):
    run_dir, fake = env
    s1 = dict(fake.settings)                       # accepted: medium length scores 4
    s2 = dict(s1, hint_timing="moderate")          # not kept: also 4, not > 4 + threshold
    fake.settings = [s1, s2, s2, s2]               # step 3 and its retry repeat s2
    with pytest.raises(ValueError, match="already proposed"):
        loop.run(run_dir, n_steps=3, mode="constrained")
    assert f"- v1: {json.dumps(s1)} (kept; optimization score overall 4.00" in fake.improver_prompts[1]
    assert f"- v2: {json.dumps(s2)} (not kept; optimization score overall 4.00" in fake.improver_prompts[2]


def test_replay_makes_no_calls_and_builds_viewer(env, tmp_path):
    run_dir, fake = env
    loop.run(run_dir, n_steps=2)
    constrained_dir = run_dir.parent / "constrained"
    loop.run(constrained_dir, n_steps=1, mode="constrained")
    calls = fake.calls
    runs = [demo.run_data(d, mode, mode, demo.replay(d, mode))
            for d, mode in [(run_dir, "prompt_only"), (constrained_dir, "constrained")]]
    assert fake.calls == calls  # everything came from the saved files
    assert [s["accepted"] for s in runs[0]["steps"]] == [True, True, False]
    assert runs[1]["steps"][1]["change"]["kind"] == "settings"
    out = tmp_path / "viewer.html"
    demo.write_viewer(runs, out)
    html = out.read_text()
    assert "__DATA__" not in html and "IMPROVED prompt 1" in html


def test_replay_with_a_missing_file_is_blocked(env, monkeypatch):
    run_dir, fake = env
    loop.run(run_dir, n_steps=1)
    (run_dir / "iter1_val.jsonl").unlink()
    monkeypatch.setattr(llm, "chat", REAL_CHAT)
    monkeypatch.setattr(llm, "_blocked", True)
    with pytest.raises(llm.CallsBlocked):
        demo.replay(run_dir, "prompt_only")


def test_demo_step_page_comes_from_the_saved_code_run(tmp_path, monkeypatch):
    data = demo_step.build()  # stops if a quote is not in the run's files
    assert data["val"]["new"] > data["val"]["current"]
    assert not data["before"]["success"] and data["after"]["success"]
    assert all(len(s) <= demo_step.MAX_EXCERPT_CHARS for p in data["parts"] for _, s in p["excerpt"])
    monkeypatch.setattr(demo_step, "OUT", tmp_path / "demo_step.html")
    monkeypatch.setattr("sys.argv", ["demo_step", "--no-open"])
    demo_step.main()
    html = (tmp_path / "demo_step.html").read_text()
    assert "__DATA__" not in html and "Your logic is sound" in html


def test_code_v0_makes_the_same_call_as_the_original_prompt(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda *args, **kwargs: calls.append((args, kwargs)) or "Hi")
    messages = [{"role": "student", "content": "My work.\nFinal answer: 1"}]
    conversation.tutor_reply(config.fill_prompt("prompt_only/tutor_v0.txt"), SCENARIOS[0], messages,
                             seed=0)
    code = code_level.initial_code()
    assert code_level.CodeTutor(code)(SCENARIOS[0], messages, {}, seed=0) == ("Hi", ["Hi"])
    assert calls[0] == calls[1]


def test_code_static_checks():
    assert code_level.static_errors(code_level.initial_code()) == []
    bad = "import os\nPROMPT = 'x'\ndef reply(a, b, c, d, e, f):\n    return open('f').read() + a.__class__.__name__\n"
    errors = code_level.static_errors(bad)
    assert "import of os is not allowed" in errors and "use of open is not allowed" in errors
    assert "use of .__class__ is not allowed" in errors
    assert any("must define reply" in e for e in code_level.static_errors("PROMPT = 'x'\n"))


def test_code_dry_run_catches_crashes_empty_replies_extra_calls_and_loops():
    head = "PROMPT = 'x'\ndef reply(problem, answer, solution, messages, state, call_tutor):\n"
    scenarios = SCENARIOS[:1]
    assert code_level.dry_run_errors(head + "    return call_tutor('s', [])\n", scenarios) == []
    assert "ZeroDivisionError" in code_level.dry_run_errors(head + "    return str(1 / 0)\n", scenarios)[0]
    assert "non-empty string" in code_level.dry_run_errors(head + "    return ''\n", scenarios)[0]
    four = head + "    return ''.join(call_tutor('s', []) for _ in range(4))\n"
    assert "more than 3 call_tutor calls" in code_level.dry_run_errors(four, scenarios)[0]
    assert "seconds" in code_level.dry_run_errors(head + "    while True:\n        pass\n",
                                                 scenarios, timeout=3)[0]


def test_code_loop_keeps_a_better_tutor_and_records_hidden_calls(env):
    run_dir, fake = env
    history = loop.run(run_dir, n_steps=1, mode="code")
    assert [h["accepted"] for h in history] == [True, True]
    assert (run_dir / "prompts" / "v1.py").read_text() == GOOD_CODE
    tutor_turns = [m for r in map(json.loads, (run_dir / "iter1_val.jsonl").read_text().splitlines())
                   for m in r["messages"] if m["role"] == "tutor"]
    assert all(len(m["calls"]) == 2 for m in tutor_turns)
    assert all(h["cost"] > 0 for h in history)


def test_code_failing_checks_twice_is_a_wasted_step(env):
    run_dir, fake = env
    bad = "import os\nPROMPT = 'x'\ndef reply(a, b, c, d, e, f):\n    return 'hi'\n"
    fake.code = [bad, bad, GOOD_CODE]
    history = loop.run(run_dir, n_steps=2, mode="code")
    assert history[1]["invalid"] and history[1]["val"] is None and not history[1]["accepted"]
    assert not (run_dir / "iter1_val.jsonl").exists()
    assert history[2]["accepted"]
    assert "v1 (not kept; failed the automated checks: import of os" in fake.improver_prompts[-1]
    data = demo.run_data(run_dir, "code", "Code", demo.replay(run_dir, "code"))
    assert data["steps"][1]["invalid"] and data["steps"][2]["change"]["kind"] == "code"
    demo.write_viewer([data], run_dir / "viewer.html")


def test_code_crash_ends_the_conversation(env):
    code = ("PROMPT = 'x'\ndef reply(problem, answer, solution, messages, state, call_tutor):\n"
            "    if 'still think' in messages[-1]['content']:\n        raise ValueError('oops')\n"
            "    return 'What did you do first?'\n")
    assert code_level.static_errors(code) == []
    rec = conversation.run_conversation(code_level.CodeTutor(code), SCENARIOS[0])
    assert rec["error"] == "ValueError: oops" and not rec["success"] and rec["n_turns"] == 2


def test_api_errors_inside_a_code_tutor_are_not_tutor_bugs(monkeypatch):
    monkeypatch.setattr(llm, "_blocked", True)
    with pytest.raises(llm.CallsBlocked):
        code_level.CodeTutor(code_level.initial_code())(
            SCENARIOS[0], [{"role": "student", "content": "hi"}], {})
    # A tutor that catches every exception still can't hide an API error.
    swallowing = ('PROMPT = "Tutor."\n\n\ndef reply(problem, answer, solution, messages, state, call_tutor):\n'
                  '    try:\n        return call_tutor(PROMPT, [{"role": "user", "content": "hi"}])\n'
                  '    except Exception:\n        return "fallback"\n')
    assert not code_level.static_errors(swallowing)

    def api_down(system, chat):
        raise llm.BudgetExceeded("cap reached")
    with pytest.raises(llm.BudgetExceeded):
        code_level.run_reply(swallowing, SCENARIOS[0], [{"role": "student", "content": "hi"}],
                             {}, api_down)


def test_budget_cutoffs():
    history = [{"iter": 0, "version": "v0", "val": 2.0, "accepted": True, "cost": 0.1}] + [
        {"iter": i, "version": f"v{i}", "val": 2.0 + i / 10, "accepted": i in (2, 5), "cost": 0.5}
        for i in range(1, 9)]
    assert budgets.pick(history, steps=4)[0]["version"] == "v2"
    assert budgets.pick(history, steps=5)[0]["version"] == "v5"
    best, steps, spent = budgets.pick(history, money=2.25)  # 4 steps cost 2.00, 5 cost 2.50
    assert best["version"] == "v2" and steps == 4 and spent == 2.0
    assert budgets.pick(history, money=2.5)[0]["version"] == "v5"


def test_ablations_hide_one_part_of_claudes_input(env):
    run_dir, fake = env
    loop.run(run_dir, n_steps=2)
    assert "Judge comment: ok" in fake.improver_prompts[0]
    assert "<past_prompt>" in fake.improver_prompts[1]

    fake.improver_prompts.clear()
    loop.run(run_dir.parent / "no_comments", n_steps=2, ablation="no_comments")
    assert all("Judge comment" not in p and "Overall: 4.00 (math_correctness 4" in p
               for p in fake.improver_prompts[1:])
    assert "<past_prompt>" in fake.improver_prompts[1]

    fake.improver_prompts.clear()
    history = loop.run(run_dir.parent / "no_past", n_steps=2, ablation="no_past")
    assert all("None yet." in p and "Judge comment: ok" in p for p in fake.improver_prompts)
    assert history[0]["ablation"] == "no_past" and [h["accepted"] for h in history] == [True, True, False]
    with pytest.raises(SystemExit, match="ablation no_past"):
        loop.run(run_dir.parent / "no_past", n_steps=2)


def test_analysis_offline(env, monkeypatch):
    run_dir, fake = env
    loop.run(run_dir, n_steps=3)  # v1 kept, v2 and v3 not: v1 is evaluated on opt 2 times
    loop.run(run_dir.parent / "code", n_steps=1, mode="code")
    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    monkeypatch.setattr("sys.argv", ["analysis", "--runs", run_dir.name, "code"])
    fake.calls = 0
    analysis.main()
    assert fake.calls == 0
    text = (run_dir.parent / "final" / "analysis.md").read_text()
    assert f"| {run_dir.name} | 3 | 1 | 2 | 0 | 0 |" in text
    assert f"| {run_dir.name} | opt | v1 | 2 | 4.00 | 0.00 |" in text
    assert "## Code tutors: code" in text and "| v1 | yes | 2.00 | 2 | yes | 0 |" in text


def test_tutor_states_answer_only_before_the_student():
    scn = {"problem": "Kiki has $90. How many scarves?", "answer": 18.0}
    talk = lambda *texts: {"messages": [{"role": ("student", "tutor")[i % 2], "content": t}
                                        for i, t in enumerate(texts)]}
    assert analysis.tutor_states_answer(talk("I got 20.", "The correct answer is 18."), scn)
    assert not analysis.tutor_states_answer(talk("I got 20.", "Check step 2.", "Oh, 18."), scn)
    # the student said it first, then the tutor repeats it: not stated by the tutor
    assert not analysis.tutor_states_answer(talk("Is it 18?", "Yes, 18 is right."), scn)
    # whole numbers only: 180, 1.18 and $1,800 are not 18
    assert not analysis.tutor_states_answer(talk("I got 20.", "180, 1.18 or $1,800?"), scn)
    # the answer is in the problem text itself: a mention can't be told apart from quoting it
    assert not analysis.tutor_states_answer(talk("I got 20.", "It's 90."),
                                            {**scn, "answer": 90.0})


def test_rerun_current_compares_with_fresh_scores(env):
    from src.data import read_jsonl
    from src.evaluate import metrics
    run_dir, fake = env
    history = loop.run(run_dir, n_steps=2, val_split=config.VAL_SPLIT, rerun_current=True)
    assert [h["accepted"] for h in history] == [True, True, False]  # 3 -> 4, then 4 is not > 4
    for i in (1, 2):  # the current tutor is rerun with the candidate's seed, the step number
        rerun = read_jsonl(run_dir / f"iter{i}_val_current.jsonl")
        assert {r["seed"] for r in rerun} == {i} == {r["seed"] for r in read_jsonl(run_dir / f"iter{i}_val.jsonl")}
        assert history[i]["val_current"] == metrics(rerun)["overall"]
    assert history[2]["val_current"] == 4  # v1 rerun, not v1's score from when it was kept
    files = ["iter1_opt", "iter1_cand_opt", "iter1_val_current", "iter1_val"]
    expected = sum(metrics(read_jsonl(run_dir / f"{f}.jsonl"))["cost"] for f in files)
    assert abs(history[1]["cost"] - expected - history[1]["improver_tokens"]["cost"]) < 1e-9


def test_setup_json_guards_resuming(env, monkeypatch):
    run_dir, fake = env
    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    argv = ["loop", "--run-id", "new", "--mode", "prompt_only", "--steps", "1"]
    monkeypatch.setattr("sys.argv", argv)
    loop.main()
    setup = json.loads((run_dir.parent / "new" / "setup.json").read_text())
    assert setup["models"]["judge"] == config.JUDGE_MODEL and setup["val_split"] == config.VAL_SPLIT
    assert (run_dir.parent / "new" / "iter1_val_current.jsonl").exists()
    loop.main()  # same setup: resumes

    monkeypatch.setattr(config, "JUDGE_MODEL", "another/judge")
    with pytest.raises(SystemExit, match="different setup"):
        loop.main()

    loop.run(run_dir, n_steps=1)  # a run made the old way, without setup.json
    monkeypatch.setattr("sys.argv", ["loop", "--run-dir", str(run_dir), "--mode", "prompt_only", "--steps", "1"])
    with pytest.raises(SystemExit, match="before 2026-12-01"):
        loop.main()
    monkeypatch.setattr("sys.argv", ["loop", "--run-dir", str(run_dir), "--mode", "prompt_only",
                                     "--steps", "1", "--replay"])
    loop.main()  # replay still works, the old way
    assert not (run_dir / "setup.json").exists()


def test_add_val90_keeps_existing_splits(env, monkeypatch):
    from src import data
    extra = [dict(SCENARIOS[0], id=f"x{k}", qid=f"x{k}") for k in range(config.EXTRA_VAL)]
    # opt, val and heldout are the same 4 scenarios in the test splits, so use 1 problem each
    monkeypatch.setattr(config, "SPLIT_SIZES", {"opt": 1, "val": 1, "heldout": 1})
    for name, k in [("opt", 0), ("val", 1), ("heldout", 2)]:
        (config.SPLITS_DIR / f"{name}.jsonl").write_text(json.dumps(SCENARIOS[k]) + "\n")
    order = [s["id"] for s in SCENARIOS[:3]] + [s["id"] for s in extra]
    by_qid = {s["id"]: s for s in SCENARIOS[:3] + extra}
    monkeypatch.setattr(data, "shuffled_problems", lambda: (order, by_qid))
    data.add_val90()
    assert [s["id"] for s in data.load_split("val90")] == ["1"] + [s["id"] for s in extra]
    data.add_val60()  # the first 60 problems of val90
    assert [s["id"] for s in data.load_split("val60")] == ["1"] + [s["id"] for s in extra[:59]]
    monkeypatch.setattr(data, "shuffled_problems", lambda: (order[::-1], by_qid))
    with pytest.raises(SystemExit, match="doesn't match"):
        data.add_val90()


def test_reasoning_effort_is_sent_only_when_set(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    sent = []

    def create(**kwargs):
        sent.append(kwargs["extra_body"])
        return NS(usage=NS(prompt_tokens=1, completion_tokens=1, model_extra={"cost": 0.0}),
                  model_extra={"provider": "P"}, choices=[NS(message=NS(content="hi"))])
    monkeypatch.setattr(llm, "_client", NS(chat=NS(completions=NS(create=create))))
    monkeypatch.setattr(llm, "_blocked", False)
    monkeypatch.setattr(config, "LEDGER_PATH", tmp_path / "ledger.jsonl")
    monkeypatch.setattr(config, "REASONING_EFFORT", {"some/model": "low"})
    llm.chat("some/model", [{"role": "user", "content": "hi"}], 0.0)
    llm.chat("other/model", [{"role": "user", "content": "hi"}], 0.0)
    assert sent[0]["reasoning"] == {"effort": "low"} and "reasoning" not in sent[1]


def test_strict_student_prompt_fills_every_field():
    assert config.STUDENT_PROMPT == "student_strict.txt"
    text = conversation.student_prompt(SCENARIOS[0])
    assert "{" not in text and SCENARIOS[0]["misconception"] in text and "you are not aware of it" in text


def test_empty_reply_is_retried_with_another_seed(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    seeds, replies = [], iter(["", "hi"])

    def create(**kwargs):
        seeds.append(kwargs["seed"])
        return NS(usage=NS(prompt_tokens=1, completion_tokens=1, model_extra={"cost": 0.0}),
                  model_extra={"provider": "P"}, choices=[NS(message=NS(content=next(replies)))])
    monkeypatch.setattr(llm, "_client", NS(chat=NS(completions=NS(create=create))))
    monkeypatch.setattr(llm, "_blocked", False)
    monkeypatch.setattr(config, "LEDGER_PATH", tmp_path / "ledger.jsonl")
    assert llm.chat("some/model", [{"role": "user", "content": "hi"}], 0.0, seed=4) == "hi"
    assert seeds == [4, 5]


def test_combined_design_must_give_back_the_current_prompt(env):
    run_dir, fake = env
    fake.settings = {"opening": "keep", "tone": "neutral", "hints": "keep"}
    bad = {"template": "Something else. {opening} {tone} {hints}", "settings": {
        name: {"values": {"keep": "", "other": "Text."}} for name in ["opening", "tone", "hints"]}}
    fake.design = [bad, None]  # step 2's design: invalid, then valid on the retry
    history = loop.run(run_dir, n_steps=2, mode="combined")
    assert "which is not the current prompt" in fake.design_prompts[1]
    assert (run_dir / "design_call_iter2_retry.txt").exists() and not history[2].get("invalid")
    design = json.loads((run_dir / "design_iter2.json").read_text())
    assert combined.render(combined.keep_all(design), design) == "IMPROVED prompt 1\n"
    assert combined.check_design(dict(bad, template="{opening} {tone}"), "x") \
        .startswith("the template's slots")


def test_combined_copies_free_steps_from_a_prompt_only_run(env, monkeypatch):
    run_dir, fake = env
    real = dict(val_split=config.VAL_SPLIT, rerun_current=True)  # as real runs are made
    loop.run(run_dir, n_steps=2, **real)  # prompt-only: v1 kept, v2 not
    (run_dir / "setup.json").write_text(json.dumps(loop.current_setup("prompt_only")))
    monkeypatch.setattr(config, "COMBINED_FREE_STEPS", 2)
    dst = run_dir.parent / "combined"
    combined.copy_free_steps(run_dir, dst)
    n_prompts = len(fake.improver_prompts)
    fake.settings = {"opening": "keep", "tone": "neutral", "hints": "keep"}
    history = loop.run(dst, n_steps=3, mode="combined", **real)

    source = json.loads((run_dir / "history.json").read_text())
    assert [(h["version"], h["val"], h["accepted"]) for h in history[:3]] == \
        [(h["version"], h["val"], h["accepted"]) for h in source]
    assert len(fake.improver_prompts) == n_prompts + 1  # only step 3's settings call is new
    assert len(fake.design_prompts) == 1
    setup = json.loads((dst / "setup.json").read_text())
    assert setup["mode"] == "combined" and setup["free_steps_copied_from"] == run_dir.name
    with pytest.raises(SystemExit, match="already has steps"):
        combined.copy_free_steps(run_dir, dst)


def test_current_tutor_opt_results_are_reused(env):
    run_dir, fake = env
    history = loop.run(run_dir, n_steps=3, reuse_current_opt=True)  # v1 kept, v2 and v3 not
    assert [h["accepted"] for h in history] == [True, True, False, False]
    assert (run_dir / "iter1_opt.jsonl").exists()
    assert not (run_dir / "iter2_opt.jsonl").exists() and not (run_dir / "iter3_opt.jsonl").exists()
    assert [h["current_opt"] for h in history[1:]] == \
        ["iter1_opt.jsonl", "iter1_cand_opt.jsonl", "iter1_cand_opt.jsonl"]
    assert "[IMPROVED]" in fake.improver_prompts[1]  # step 2 shows v1's opt conversations
    # step 2 costs what it costs without reuse, minus the current tutor's opt run
    from src.data import read_jsonl
    from src.evaluate import metrics
    plain = loop.run(run_dir.parent / "no_reuse", n_steps=3)
    opt2 = metrics(read_jsonl(run_dir.parent / "no_reuse" / "iter2_opt.jsonl"))["cost"]
    assert opt2 > 0 and history[2]["cost"] == pytest.approx(plain[2]["cost"] - opt2)
    calls = fake.calls

    calls = fake.calls
    loop.run(run_dir, n_steps=3, reuse_current_opt=True)  # resume: everything is reused
    assert fake.calls == calls


def test_a_run_can_start_from_another_runs_first_evaluations(env, monkeypatch):
    run_dir, fake = env
    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    real = dict(val_split=config.VAL_SPLIT, rerun_current=True, reuse_current_opt=True)
    loop.run(run_dir, n_steps=1, **real)  # prompt-only
    (run_dir / "setup.json").write_text(json.dumps(loop.current_setup("prompt_only")))
    code_dir = run_dir.parent / "code"
    loop.copy_start(run_dir, code_dir)
    calls = fake.calls
    loop.run(code_dir, n_steps=1, mode="code", **real)
    for name in loop.SHARED_START:  # reused, not rerun
        assert (code_dir / name).read_text() == (run_dir / name).read_text(), name
    # only the candidate's opt and val runs (4 problems x 2 runs x 2 conversation turns of
    # 2 tutor calls + 1 student call + 1 judge call each) and Claude's call are new
    assert fake.calls - calls == 4 * 2 * (2 * 3 + 1) + 1
    with pytest.raises(SystemExit, match="already has steps"):
        loop.copy_start(run_dir, code_dir)
    (run_dir / "setup.json").write_text(json.dumps(dict(loop.current_setup("prompt_only"), val_split="val")))
    with pytest.raises(SystemExit, match="different setup"):
        loop.copy_start(run_dir, run_dir.parent / "other")


def test_heldout_does_not_rescore_val_when_the_loop_judge_is_the_evaluation_judge(env, monkeypatch):
    run_dir, fake = env
    loop.run(run_dir, n_steps=1, val_split=config.VAL_SPLIT, rerun_current=True)
    (run_dir / "setup.json").write_text(json.dumps(loop.current_setup("prompt_only")))
    assert config.JUDGE_MODEL == config.EVAL_JUDGE_MODEL
    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    monkeypatch.setattr("sys.argv", ["heldout", "--runs", run_dir.name])
    heldout.main()
    final = run_dir.parent / "final"
    assert not list(final.glob("val_*.jsonl"))  # val conversations were used as scored
    summary = (final / "summary.md").read_text()
    assert f"| {run_dir.name} start (v0) | 3.00 |" in summary
    assert f"| {run_dir.name} best within 5 steps (v1) | 4.00 |" in summary


def test_combined_alternates_free_and_settings_steps(env, monkeypatch):
    run_dir, fake = env
    assert config.COMBINED_FREE_STEPS == 1  # E M E M
    s1 = {"opening": "keep", "tone": "neutral", "hints": "keep"}
    s2 = {"opening": "warm", "tone": "keep", "hints": "keep"}
    fake.settings = [s1, s2]
    history = loop.run(run_dir, n_steps=4, mode="combined")

    # 1: rewrite, kept (4 > 3); 2: settings from it, 4 = 4; 3: rewrite, 4 = 4; 4: settings from 3
    assert [h["accepted"] for h in history] == [True, True, False, False, False]
    assert (run_dir / "prompts" / "v1.txt").read_text().strip() == "IMPROVED prompt 1"
    assert (run_dir / "prompts" / "v2.txt").read_text() == "IMPROVED prompt 1 Stay neutral.\n"
    assert (run_dir / "prompts" / "v3.txt").read_text().strip() == "IMPROVED prompt 2"
    assert (run_dir / "prompts" / "v4.txt").read_text() == "Greet the student. IMPROVED prompt 1\n"
    assert (run_dir / "design_iter2.json").exists() and (run_dir / "design_iter4.json").exists()
    assert not (run_dir / "design.json").exists()
    step2, step4 = fake.design_prompts
    # step 2: the rewrite was kept, so the other prompt is the one it replaced (v0)
    assert "<current_prompt>\nIMPROVED prompt 1\n</current_prompt>" in step2
    assert "### v1: your free rewrite (kept: it is the current prompt" in step2
    assert "### v0: the prompt your rewrite replaced\n<past_prompt>\nYou are a patient math tutor." in step2
    # step 4: the rewrite wasn't kept, so it is the other prompt
    assert "### v3: your free rewrite (not kept" in step4
    assert "<past_prompt>\nIMPROVED prompt 2\n</past_prompt>" in step4 and "### v0" not in step4
    # step 3's rewrite sees the settings step's prompt among the earlier candidates
    assert "v2 (not kept; optimization score" in fake.improver_prompts[2]
    assert "<past_prompt>\nIMPROVED prompt 1 Stay neutral.\n</past_prompt>" in fake.improver_prompts[2]
    assert loop.current_setup("combined")["free_steps"] == 1

    calls = fake.calls
    loop.run(run_dir, n_steps=4, mode="combined")  # resume: everything is reused
    assert fake.calls == calls


def test_combined_alternate_settings_step_without_a_valid_design_is_wasted(env):
    run_dir, fake = env
    fake.design = [{"template": "x"}, {"template": "x"}]
    history = loop.run(run_dir, n_steps=3, mode="combined")
    assert history[2]["invalid"] and not (run_dir / "design_iter2.json").exists()
    assert (run_dir / "design_call_iter2_retry.txt").exists()
    assert not history[3].get("invalid")  # step 3 is a rewrite again


def test_copy_steps_from_a_run_with_another_threshold(env, monkeypatch):
    run_dir, fake = env
    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    real = dict(val_split=config.VAL_SPLIT, rerun_current=True, reuse_current_opt=True)
    monkeypatch.setattr(config, "ACCEPT_THRESHOLD", 5.0)  # nothing is kept: 4 vs 3 each step
    loop.run(run_dir, n_steps=3, **real)
    (run_dir / "setup.json").write_text(json.dumps(loop.current_setup("prompt_only")))

    same = run_dir.parent / "same"  # same threshold: every step is copied and replays for free
    assert loop.copy_steps(run_dir, same, "prompt_only") == 3
    calls = fake.calls
    loop.run(same, n_steps=3, **real)
    assert fake.calls == calls

    monkeypatch.setattr(config, "ACCEPT_THRESHOLD", 0.0)  # step 1 is now kept
    new = run_dir.parent / "new"
    assert loop.copy_steps(run_dir, new, "prompt_only") == 1
    assert (new / "iter1_val.jsonl").exists() and (new / "prompts" / "v1.txt").exists()
    assert not (new / "iter2_val.jsonl").exists() and not (new / "improver_iter2.txt").exists()
    n_prompts = len(fake.improver_prompts)
    history = loop.run(new, n_steps=3, **real)
    assert [h["accepted"] for h in history] == [True, True, False, False]
    assert len(fake.improver_prompts) == n_prompts + 2  # steps 2 and 3 are new
    assert "IMPROVED prompt 1" in fake.improver_prompts[-2].split("## Current tutor prompt")[1][:200]

    with pytest.raises(SystemExit, match="already has steps"):
        loop.copy_steps(run_dir, new, "prompt_only")
    with pytest.raises(SystemExit, match="different setup"):
        loop.copy_steps(run_dir, run_dir.parent / "code", "code")



def test_optimizer_ablations_copy_only_the_steps_they_share(env, monkeypatch):
    run_dir, fake = env
    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    real = dict(val_split=config.VAL_SPLIT, rerun_current=True, reuse_current_opt=True)
    loop.run(run_dir, n_steps=3, **real)  # the full optimizer: v1 kept (3 -> 4), v2 and v3 not
    (run_dir / "setup.json").write_text(json.dumps(loop.current_setup("prompt_only")))

    # no validation gate: step 1 is copied and replayed, then every candidate is kept unvalidated
    gate = run_dir.parent / "no_val_gate"
    assert loop.copy_steps(run_dir, gate, "prompt_only", "no_val_gate") == 1
    (gate / "setup.json").write_text(json.dumps(loop.current_setup("prompt_only", "no_val_gate")))
    n_prompts = len(fake.improver_prompts)
    history = loop.run(gate, n_steps=3, ablation="no_val_gate", **real)
    assert [h["accepted"] for h in history] == [True] * 4
    assert [h["val"] for h in history[1:]] == [None] * 3
    assert len(fake.improver_prompts) == n_prompts + 2  # steps 2 and 3 are new
    assert not (gate / "iter2_val.jsonl").exists() and not (gate / "iter2_val_current.jsonl").exists()
    assert budgets.pick(history, steps=3)[0]["version"] == "v3"

    # the held-out comparison skips validation rows that don't exist
    monkeypatch.setattr("sys.argv", ["heldout", "--runs", "no_val_gate", "--steps", "3",
                                     "--money", "100"])
    heldout.main()
    assert (run_dir.parent / "final" / "heldout_no_val_gate_v3.jsonl").exists()

    # no memory: only step 1 (no earlier proposals yet) is shared; no comments: none is
    assert loop.copy_steps(run_dir, run_dir.parent / "no_past", "prompt_only", "no_past") == 1
    with pytest.raises(SystemExit, match="--start-from"):
        loop.copy_steps(run_dir, run_dir.parent / "no_comments", "prompt_only", "no_comments")
    with pytest.raises(SystemExit, match="ablated run"):
        loop.copy_steps(gate, run_dir.parent / "other", "prompt_only")


def test_heldout_all_current_reports_every_budget(env, monkeypatch):
    run_dir, fake = env
    loop.run(run_dir, n_steps=2, val_split=config.VAL_SPLIT, rerun_current=True)  # v1 kept, v2 not
    (run_dir / "setup.json").write_text(json.dumps(loop.current_setup("prompt_only")))
    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    monkeypatch.setattr("sys.argv", ["heldout", "--runs", run_dir.name, "--all-current"])
    heldout.main()
    final = run_dir.parent / "final"
    assert (final / f"heldout_{run_dir.name}_v1.jsonl").exists()
    assert not (final / f"heldout_{run_dir.name}_v2.jsonl").exists()  # never the current tutor
    summary = (final / "summary.md").read_text()
    assert f"| {run_dir.name} kept at step 1 (v1) | 4.00 |" in summary
    assert "| 1 step | v1: 4.00 (+1.00) |" in summary and "| 2 steps | v1: 4.00 (+1.00) |" in summary
    assert "| $1 | v1: 4.00 (+1.00) |" in summary  # the fake's steps cost well under $1


def test_human_eval_is_blind_and_reports_agreement(env, tmp_path):
    from src import human_eval
    final = tmp_path / "final"
    final.mkdir()
    for tutor, score in [("a", 2), ("b", 4)]:
        recs = [{"scenario_id": s["id"], "success": True, "n_turns": 2,
                 "messages": [{"role": "student", "content": "My work."},
                              {"role": "tutor", "content": f"Tutor {tutor} asks.", "calls": ["x"]}],
                 "scores": {d: score for d in config.RUBRIC_DIMS}} for s in SCENARIOS]
        (final / f"heldout_{tutor}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
    folder = tmp_path / "human"
    assert human_eval.sample(final, ["a", "b"], 3, folder) == 6
    items = json.loads((folder / "items.json").read_text())
    text = json.dumps(items)
    assert '"scores"' not in text and '"calls"' not in text and '"tutor": "a"' not in text
    assert "## How to grade" not in items["rubric"] and "most tutors" in items["rubric"].lower()
    key = json.loads((folder / "key.json").read_text())
    with pytest.raises(ValueError):
        human_eval.save_rating(folder, {"id": "item1", "scores": {"scaffolding": 3}})
    for item_id, k in key.items():  # the human agrees with the judge's order, one point higher
        human_eval.save_rating(folder, {"id": item_id, "scores": {
            d: k["judge"][d] + 1 for d in config.RUBRIC_DIMS}})
    report = human_eval.report(folder)
    assert "| overall | 1.00 | 4.00 | 3.00 | 100% |" in report
    assert "orders 3 of 3 the same way" in report
    with pytest.raises(SystemExit, match="already has items"):
        human_eval.sample(final, ["a", "b"], 3, folder)


def test_human_eval_page_shows_the_judges_scores_but_never_the_tutor(env, tmp_path):
    import threading
    import urllib.request
    from functools import partial
    from http.server import ThreadingHTTPServer
    from src import human_eval
    final = tmp_path / "final"
    final.mkdir()
    for tutor, score in [("a", 2), ("b", 4)]:
        recs = [{"scenario_id": s["id"], "success": True, "n_turns": 2,
                 "messages": [{"role": "student", "content": "My work."}],
                 "scores": {d: score for d in config.RUBRIC_DIMS}} for s in SCENARIOS]
        (final / f"heldout_{tutor}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
    folder = tmp_path / "human"
    human_eval.sample(final, ["a", "b"], 3, folder)
    key = json.loads((folder / "key.json").read_text())
    judge = {i: k["judge"] for i, k in key.items()}
    first = next(iter(key))
    mine = {d: 3 for d in config.RUBRIC_DIMS}
    assert human_eval.judge_scores(folder) == judge

    def serve(show_judge):
        """(base URL, server) of a page on a free port."""
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(
            human_eval.Handler, folder=folder, show_judge=show_judge))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_address[1]}", server

    def get(url):
        return json.loads(urllib.request.urlopen(url).read())

    def post(url, body):
        request = urllib.request.Request(url, json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(request).read().decode()

    base, server = serve(show_judge=True)
    served = urllib.request.urlopen(base + "/judge.json").read().decode()
    assert json.loads(served) == {"enabled": True, "scores": judge} and '"tutor"' not in served
    assert json.loads(post(base + "/rate", {"id": first, "scores": mine})) == {"rated": 1}
    post(base + "/rate", {"id": first, "scores": {**mine, "adaptation": 4}})  # still editable
    assert json.loads((folder / "ratings.json").read_text())[first]["scores"]["adaptation"] == 4
    server.shutdown()
    base, server = serve(show_judge=False)  # --blind
    assert get(base + "/judge.json") == {"enabled": False, "scores": {}}
    server.shutdown()


def test_tutor_ablation_variants_remove_one_part_each():
    from src import tutor_ablations as ablations
    with pytest.raises(ValueError):  # an edit whose text isn't in the file must fail loudly
        ablations.edit("x = 1\n", [("y = 2\n", "y = 3\n")])
    design = {"template": "Tutor. {a} {b}{c}",
              "settings": {"a": {"values": {"keep": "", "on": "Check."}},
                           "b": {"values": {"keep": "", "on": "Hint."}},
                           "c": {"values": {"keep": "", "on": " Short."}}}}
    variants = ablations.combined_variants(design, {"a": "on", "b": "on", "c": "keep"})
    assert [(name, prompt) for name, _, prompt in variants] == [
        ("keep_a", "Tutor. Hint.\n"), ("keep_b", "Tutor. Check.\n")]
    code = ablations.edit(GOOD_CODE, [])
    assert ablations.prompt_of(code) == "IMPROVED code tutor. Ask one guiding question."


def test_loop_limit_is_a_small_recorded_run(env, monkeypatch):
    run_dir, _ = env
    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    monkeypatch.setattr("sys.argv", ["loop", "--run-id", "small", "--mode", "prompt_only",
                                     "--steps", "1", "--limit", "2"])
    loop.main()
    small = run_dir.parent / "small"
    assert json.loads((small / "setup.json").read_text())["limit"] == 2
    for name in ["iter0_val.jsonl", "iter1_opt.jsonl", "iter1_cand_opt.jsonl", "iter1_val.jsonl"]:
        assert len((small / name).read_text().splitlines()) == 2
    monkeypatch.setattr("sys.argv", ["loop", "--run-id", "small", "--mode", "prompt_only",
                                     "--steps", "1"])
    with pytest.raises(SystemExit, match="different setup"):  # a full run can't resume it
        loop.main()


def test_existing_results_are_read_without_calls_or_key(env, monkeypatch, capsys):
    from src import evaluate
    run_dir, fake = env
    out = run_dir.parent / "none.jsonl"
    monkeypatch.setattr("sys.argv", ["evaluate", "--prompt", "none", "--split", "val",
                                     "--out", str(out), "--limit", "1", "--show"])
    evaluate.main()  # the no-tutor baseline on one problem, printed in full
    shown = capsys.readouterr().out
    assert config.NO_TUTOR_MESSAGE in shown and "Judge:" in shown
    monkeypatch.delenv("OPENROUTER_API_KEY")
    monkeypatch.setattr(llm, "_blocked", False)
    llm.prepare_calls([out])  # everything exists: calls are blocked and no key is needed
    assert llm._blocked
    with pytest.raises(SystemExit, match="OPENROUTER_API_KEY"):
        llm.prepare_calls([out, run_dir.parent / "missing.jsonl"])
