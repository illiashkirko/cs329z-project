"""One tutoring conversation: the tutor (editable prompt) and the simulated student
(fixed misconception) alternate until the student's final answer is correct."""

from src import config, llm
from src.data import fmt_number, parse_number


def tutor_reply(prompt_text, scn: dict, messages: list, usage=None, seed=None) -> str:
    """The tutor's next message. Its system prompt is `prompt_text` plus a fixed block with
    the problem, answer and reference solution, which the improvement agent can't change.
    prompt_text=None is the no-tutor baseline: a fixed "try again" message, no model call."""
    if prompt_text is None:
        return config.NO_TUTOR_MESSAGE
    system = (f"{prompt_text.strip()}\n\n"
              f"## Problem\n{scn['problem']}\n\n"
              f"## Correct answer\n{fmt_number(scn['answer'])}\n\n"
              f"## Reference solution\n{scn['answer_text']}")
    chat = [{"role": "system", "content": system}]
    chat += [{"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
             for m in messages]
    return llm.chat(config.TUTOR_MODEL, chat, config.TUTOR_TEMPERATURE, usage=usage, seed=seed)


def student_reply(scn: dict, messages: list, usage=None, seed=None) -> str:
    """The simulated student's next message, in character with the scenario's misconception."""
    system = config.fill_prompt(
        "student.txt", profile=scn["profile"], problem=scn["problem"],
        incorrect_solution=scn["incorrect_solution"],
        wrong_answer=fmt_number(scn["wrong_answer"]), misconception=scn["misconception"])
    # A fixed first user turn, so the student's chat never starts with its own message.
    chat = [{"role": "system", "content": system},
            {"role": "user", "content": "Hi! Please walk me through how you solved the problem."}]
    chat += [{"role": "assistant" if m["role"] == "student" else "user", "content": m["content"]}
             for m in messages]
    return llm.chat(config.STUDENT_MODEL, chat, config.STUDENT_TEMPERATURE, usage=usage, seed=seed)


def run_conversation(prompt_text, scn: dict, seed: int = 0) -> dict:
    """Run one conversation, starting from the student's incorrect MathDial solution, until
    the student's 'Final answer:' is correct or MAX_TURNS tutor turns. Returns the record:
    scenario_id, seed, messages, success, n_turns and tokens per role."""
    opening = f"{scn['incorrect_solution']}\nFinal answer: {fmt_number(scn['wrong_answer'])}"
    messages = [{"role": "student", "content": opening}]
    tokens = {"tutor": {}, "student": {}}
    solved = False
    for turn in range(1, config.MAX_TURNS + 1):
        messages.append({"role": "tutor",
                         "content": tutor_reply(prompt_text, scn, messages, tokens["tutor"], seed)})
        text = student_reply(scn, messages, tokens["student"], seed)
        messages.append({"role": "student", "content": text})
        answer = parse_number(text, final_answer=True)
        if answer is not None and abs(answer - scn["answer"]) <= 1e-4 * max(1, abs(scn["answer"])):
            solved = True
            break
    return {"scenario_id": scn["id"], "seed": seed, "messages": messages,
            "success": solved, "n_turns": turn, "tokens": tokens}


def format_transcript(messages: list) -> str:
    return "\n\n".join(f"{m['role'].capitalize()}: {m['content']}" for m in messages)
