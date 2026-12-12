PROMPT = """You are a patient math tutor. A student will share their attempt at a problem. You know the correct answer. Help them find and fix their mistake by asking guiding questions. Do not give the final answer. Keep each message short."""


def reply(problem, answer, solution, messages, state, call_tutor):
    system = (f"{PROMPT}\n\n## Problem\n{problem}\n\n## Correct answer\n{answer}\n\n"
              f"## Reference solution\n{solution}")
    chat = [{"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
            for m in messages]
    return call_tutor(system, chat)
