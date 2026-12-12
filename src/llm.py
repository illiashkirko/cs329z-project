"""OpenRouter client (OpenAI SDK), with a cost ledger and a budget stop.

Every call that reaches the provider is appended to runs/ledger.jsonl with its tokens and
cost. If CS329Z_BUDGET_USD is set (in .env), chat() raises BudgetExceeded instead of making
a call once the ledger total reaches it (counting every process that writes to the ledger).
The tutor model is pinned to one provider (config.PROVIDER_PIN).
Print the totals with: python -m src.llm
"""

import json
import os
import threading
import time
from pathlib import Path

from openai import OpenAI, RateLimitError

from src import config

# The SDK retries 429 / 5xx / connection errors with exponential backoff.
_client = OpenAI(base_url=config.OPENROUTER_BASE_URL,
                 api_key=os.environ.get("OPENROUTER_API_KEY", ""), max_retries=6, timeout=120)

_ledger_lock = threading.Lock()
_spent = 0.0  # ledger total, as of the last _ledger_total()
_ledger_pos = 0  # bytes of the ledger read so far


def _ledger_total() -> float:
    """Total cost in the ledger. Reads only the lines added since the last call, including
    those written by other processes, so runs in parallel share one budget. Call with
    _ledger_lock held."""
    global _spent, _ledger_pos
    if not config.LEDGER_PATH.exists():
        return _spent
    with open(config.LEDGER_PATH, "rb") as f:
        f.seek(_ledger_pos)
        data = f.read()
    end = data.rfind(b"\n") + 1  # complete lines only: another process may be mid-write
    for line in data[:end].splitlines():
        try:
            _spent += json.loads(line).get("cost_usd", 0)
        except json.JSONDecodeError:
            pass
    _ledger_pos += end
    return _spent


def provider(model: str) -> dict:
    """OpenRouter's provider routing for `model`: pinned to one provider, or any but the ignored."""
    if model in config.PROVIDER_PIN:
        return {"order": [config.PROVIDER_PIN[model]], "allow_fallbacks": False}
    return {"ignore": config.PROVIDER_IGNORE}


class BudgetExceeded(RuntimeError):
    """The ledger total reached CS329Z_BUDGET_USD, so no more calls are made."""


class CallsBlocked(RuntimeError):
    """An API call was needed while calls are blocked (a replay found a saved file missing)."""


_blocked = False


def block_calls() -> None:
    """Make every later chat() raise CallsBlocked: used to replay saved runs with no API calls."""
    global _blocked
    _blocked = True


def prepare_calls(paths) -> None:
    """Get ready to produce the result files `paths`. If they all exist they are only read: API
    calls are blocked, so no API key is needed and nothing can be spent by mistake. Otherwise
    the setup is checked for real calls (config.check_ready)."""
    if all(Path(p).exists() for p in paths):
        block_calls()
    else:
        config.check_ready()


def chat(model, messages, temperature, usage=None, seed=None, json_mode=False) -> str:
    """One chat completion; returns the reply text. If `usage` is a dict, this call's
    prompt_tokens, completion_tokens and cost are added to it."""
    if _blocked:
        raise CallsBlocked(f"API calls are blocked (replay), but a {model} call was needed: "
                           "a saved file is missing")
    cap = os.environ.get("CS329Z_BUDGET_USD")
    if cap:
        with _ledger_lock:
            spent = _ledger_total()
        if spent >= float(cap):
            raise BudgetExceeded(f"Spent ${spent:.2f} of the ${float(cap):.2f} cap set by "
                                 "CS329Z_BUDGET_USD. Raise the cap in .env if you mean to continue.")

    kwargs = {"model": model, "messages": messages, "temperature": temperature,
              "extra_body": {"usage": {"include": True}, "provider": provider(model)}}
    if model in config.REASONING_EFFORT:
        kwargs["extra_body"]["reasoning"] = {"effort": config.REASONING_EFFORT[model]}
    if seed is not None:
        kwargs["seed"] = seed
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    for attempt in range(3):
        if attempt and seed is not None:  # with the same seed, some models repeat an empty reply
            kwargs["seed"] = seed + attempt
        for wait in [30, 60, 120, 240, None]:  # upstream rate limits can outlast the SDK's retries
            try:
                resp = _client.chat.completions.create(**kwargs)
                break
            except RateLimitError:
                if wait is None:
                    raise
                time.sleep(wait)
        u = resp.usage
        call = {"prompt_tokens": (u.prompt_tokens if u else 0) or 0,
                "completion_tokens": (u.completion_tokens if u else 0) or 0,
                "cost": ((u.model_extra or {}).get("cost") if u else 0) or 0}
        with _ledger_lock:  # every attempt is charged, so every attempt is recorded
            config.LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(config.LEDGER_PATH, "a") as f:
                f.write(json.dumps({"ts": round(time.time(), 3), "model": model,
                                     "provider": (resp.model_extra or {}).get("provider"),
                                     "prompt_tokens": call["prompt_tokens"],
                                     "completion_tokens": call["completion_tokens"],
                                     "cost_usd": call["cost"]}) + "\n")
        if usage is not None:
            for key, value in call.items():
                usage[key] = usage.get(key, 0) + value
        text = resp.choices[0].message.content if resp.choices else None
        if text and text.strip():
            return text.strip()
    raise RuntimeError(f"{model} returned an empty response 3 times")


def main():
    """Print spending from the ledger, by model."""
    by_model = {}
    rows = [json.loads(line) for line in config.LEDGER_PATH.read_text().splitlines() if line.strip()] \
        if config.LEDGER_PATH.exists() else []
    for row in rows:
        m = by_model.setdefault(row["model"], {"calls": 0, "tokens": 0, "usd": 0.0})
        m["calls"] += 1
        m["tokens"] += row["prompt_tokens"] + row["completion_tokens"]
        m["usd"] += row["cost_usd"]
    for model, m in sorted(by_model.items()):
        print(f"{model:40s} {m['calls']:6d} calls {m['tokens']:12,d} tokens  ${m['usd']:.2f}")
    cap = os.environ.get("CS329Z_BUDGET_USD")
    print(f"{'total':40s} {len(rows):6d} calls {'':19s}  ${sum(m['usd'] for m in by_model.values()):.2f}"
          + (f" of ${float(cap):.2f} cap" if cap else " (no CS329Z_BUDGET_USD cap set)"))


if __name__ == "__main__":
    main()
