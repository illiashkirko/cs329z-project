"""End-to-end test of loop + report with a fake LLM (no API calls)."""

import json

import pytest

from src import config, demo, heldout, llm, loop, report

REAL_CHAT = llm.chat  # the env fixture replaces llm.chat with a fake

SCENARIOS = [
    {"id": str(i), "qid": str(i), "problem": f"Problem number {i}?", "answer": 10.0 + i,
     "answer_text": "Reference solution.", "incorrect_solution": "My work.", "wrong_answer": 1.0,
     "misconception": "adds instead of subtracts", "profile": "A 7th grade student."}
    for i in range(4)
]
ANSWERS = {s["problem"]: s["answer"] for s in SCENARIOS}


class FakeLLM:
    def __init__(self):
        self.calls = 0
        self.improver_calls = 0
        self.improver_prompts = []
        # 2 changes from the defaults; a list of dicts is replied one per call
        from src import constrained
        self.settings = dict(constrained.load_settings()["default"], praise="neutral",
                             examples="simpler_numbers")

    def __call__(self, model, messages, temperature, usage=None, seed=None, json_mode=False):
        self.calls += 1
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
        if "## Correct answer" in first:  # tutor: tells the judge whether it runs an improved prompt
            improved = "IMPROVED" in first or "Stay neutral" in first
            return f"[{'IMPROVED' if improved else 'base'}] What did you do first?"
        if first.startswith("You are an expert in math education"):  # judge
            s = 4 if "IMPROVED" in first else 3
            return json.dumps({d: s for d in config.RUBRIC_DIMS} | {"comment": "ok"})
        if first.startswith("You are improving"):
            self.improver_prompts.append(first)
        if first.startswith("You are improving an AI math tutor by choosing its settings"):
            settings = self.settings.pop(0) if isinstance(self.settings, list) else self.settings
            return f"<analysis>Messages too short.</analysis>\n<settings>{json.dumps(settings)}</settings>"
        if first.startswith("You are improving"):
            self.improver_calls += 1
            return f"<analysis>Too few questions.</analysis>\n<prompt>IMPROVED prompt {self.improver_calls}</prompt>"
        raise AssertionError(f"unexpected prompt: {first[:80]}")


@pytest.fixture
def env(tmp_path, monkeypatch):
    splits = tmp_path / "splits"
    splits.mkdir()
    for name in ["opt", "val", "heldout"]:
        (splits / f"{name}.jsonl").write_text("".join(json.dumps(s) + "\n" for s in SCENARIOS))
    monkeypatch.setattr(config, "SPLITS_DIR", splits)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-key")  # check_ready() needs one; no real calls
    fake = FakeLLM()
    monkeypatch.setattr(llm, "chat", fake)
    return tmp_path / "run", fake


def test_loop_accepts_rejects_and_resumes(env, monkeypatch):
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

    monkeypatch.setattr(config, "RUNS_DIR", run_dir.parent)
    monkeypatch.setattr("sys.argv", ["report", "--run-id", run_dir.name])
    report.main()
    out = run_dir / "report"
    for name in ["summary.md", "val_curve.png", "prompt_diff.md", "examples.md"]:
        assert (out / name).exists(), name
    assert "IMPROVED prompt 1" in (out / "prompt_diff.md").read_text()


def test_judge_parse_failure_is_excluded(env, monkeypatch):
    from src.evaluate import judge

    monkeypatch.setattr(llm, "chat", lambda *args, **kwargs: "not json at all")
    rec = {"messages": [{"role": "student", "content": "hi"}], "success": False, "n_turns": 10,
           "tokens": {}}
    judge(SCENARIOS[0], rec)
    assert rec["scores"] is None and rec["overall"] is None


def test_budget_stop(monkeypatch):
    monkeypatch.setenv("CS329Z_BUDGET_USD", "5")
    monkeypatch.setattr(llm, "_spent", 5.0)
    with pytest.raises(llm.BudgetExceeded):
        llm.chat("any/model", [{"role": "user", "content": "hi"}], 0.0)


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
    for name in ["no tutor", "original prompt", f"{run_dir.name} best (v1)", "constrained best (v1)"]:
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

