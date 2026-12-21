"""Runs the assistant on Groq's free plan instead of Claude.

Save a key once:  python groq_chat.py
It offers the same call chat.py makes to Claude, and translates each way.
"""
import getpass
import json
import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace as NS

import anthropic
import httpx

log = logging.getLogger("groq")
URL = "https://api.groq.com/openai/v1"
MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
KEY_FILE = Path(__file__).parent / ".groq-key"
MAX_TOKENS = 1500  # the free plan allows 8,000 tokens a minute in total
MAX_WAIT = 8       # seconds a visitor may wait for a busy free plan


def key():
    saved = KEY_FILE.read_text().strip() if KEY_FILE.exists() else ""
    return os.environ.get("GROQ_API_KEY", "").strip() or saved


def field(block, name):
    return block.get(name) if isinstance(block, dict) else getattr(block, name, None)


def to_groq(system, messages):
    out = [{"role": "system", "content": system}]
    for m in messages:
        if isinstance(m["content"], str):
            out.append({"role": m["role"], "content": m["content"]})
        elif m["role"] == "assistant":
            words = "\n".join(field(b, "text") for b in m["content"] if field(b, "type") == "text")
            calls = [{"id": field(b, "id"), "type": "function",
                      "function": {"name": field(b, "name"), "arguments": json.dumps(field(b, "input"))}}
                     for b in m["content"] if field(b, "type") == "tool_use"]
            out.append({"role": "assistant", "content": words or None, **({"tool_calls": calls} if calls else {})})
        else:
            out += [{"role": "tool", "tool_call_id": r["tool_use_id"],
                     "content": ("Error: " if r.get("is_error") else "") + r["content"]} for r in m["content"]]
    return out


class Groq:
    def __init__(self, api_key, transport=None):
        self.http = httpx.Client(timeout=30.0, transport=transport, headers={"Authorization": f"Bearer {api_key}"})
        self.beta = NS(messages=NS(create=self.create))

    def create(self, *, system, tools, messages, **_):  # the other settings are Claude-only
        body = {
            "model": MODEL, "max_completion_tokens": MAX_TOKENS, "messages": to_groq(system, messages),
            "tools": [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]}
        if MODEL.startswith("openai/gpt-oss"):
            body |= {"reasoning_effort": "low", "include_reasoning": False}
        try:
            r = self.http.post(f"{URL}/chat/completions", json=body)
            if r.status_code == 429:
                wait = float(r.headers.get("retry-after", MAX_WAIT + 1))
                if wait <= MAX_WAIT:
                    time.sleep(wait)
                    r = self.http.post(f"{URL}/chat/completions", json=body)
            if r.status_code != 200:
                raise anthropic.AnthropicError(f"Groq error {r.status_code}: {r.text[:300]}")
            choice = r.json()["choices"][0]
            message = choice["message"]
            content = [NS(type="text", text=message["content"])] if message.get("content") else []
            for c in message.get("tool_calls") or []:
                data = json.loads(c["function"]["arguments"])
                if not isinstance(data, dict):
                    raise ValueError("tool input is not an object")
                content.append(NS(type="tool_use", id=c["id"], name=c["function"]["name"], input=data))
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as e:
            raise anthropic.AnthropicError(f"Groq call failed: {type(e).__name__}: {e}") from e
        stop = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens"}
        return NS(stop_reason=stop.get(choice.get("finish_reason"), "other"), content=content)


def main():
    entered = getpass.getpass("Paste your Groq key (it stays hidden), then press Return: ").strip()
    if not entered:
        raise SystemExit("Nothing entered. No key was saved.")
    try:
        r = httpx.get(f"{URL}/models", headers={"Authorization": f"Bearer {entered}"}, timeout=20)
    except (httpx.HTTPError, ValueError) as e:
        raise SystemExit(f"Could not check the key ({type(e).__name__}). It was not saved.")
    if r.status_code != 200:
        raise SystemExit(f"Groq did not accept that key (error {r.status_code}). It was not saved.")
    if MODEL not in {m["id"] for m in r.json()["data"]}:
        raise SystemExit(f"The key works, but {MODEL} isn't available to it. It was not saved.")
    KEY_FILE.unlink(missing_ok=True)
    with open(os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(entered)
    print("Key works and is saved. Now run: python app.py")


if __name__ == "__main__":
    main()
