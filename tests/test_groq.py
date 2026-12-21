import json
import sys
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
import app
import chat
import groq_chat
from test_demo import GOOD, no_real_alerts, say  # noqa: F401


def answer(text=None, call=None, reason=None):
    message = {"role": "assistant", "content": text}
    if call is not None:
        message["tool_calls"] = [{"id": "c1", "type": "function", "function": {"name": "save_service_request", "arguments": call}}]
    return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": reason or ("tool_calls" if call else "stop")}]})


def site(tmp_path, *replies):
    sent, replies = [], list(replies)

    def handle(request):
        sent.append(json.loads(request.content))
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    client = groq_chat.Groq("test-key", httpx.MockTransport(handle))
    return TestClient(app.create_app(client, tmp_path / "leads.db")), sent


def test_request_is_saved_and_conversation_continues(tmp_path):
    client, sent = site(tmp_path, answer(call=json.dumps(GOOD)), answer("Sent."), answer("Welcome."))
    first = say(client, "book me").json()
    assert first["request_saved"] and first["reply"] == "Sent."
    assert say(client, "thanks", first["session"]).json()["reply"] == "Welcome."
    assert [m["role"] for m in sent[2]["messages"]] == ["system", "user", "assistant", "tool", "assistant", "user"]
    assert sent[1]["messages"][2]["tool_calls"][0]["id"] == sent[1]["messages"][3]["tool_call_id"]
    assert sent[0]["tools"][0]["function"]["parameters"]["required"]
    assert "betas" not in sent[0] and "cache_control" not in sent[0]


def test_bad_details_go_back_to_the_ai(tmp_path):
    client, sent = site(tmp_path, answer(call=json.dumps({**GOOD, "phone": "12"})), answer("What's your number?"))
    assert say(client, "book me").json()["request_saved"] is False
    assert sent[1]["messages"][-1]["content"].startswith("Error: ")


@pytest.mark.parametrize("bad", [
    httpx.Response(401, json={}), httpx.Response(500), httpx.Response(200, text="oops"), httpx.Response(200, json={"choices": []}),
    httpx.Response(429, headers={"retry-after": "600"}), httpx.ConnectError("down"),
    answer(call="{not json"), answer(call="[]"), answer("cut o", reason="length"), answer("")])
def test_problems_give_the_phone_number(tmp_path, bad):
    client, _ = site(tmp_path, bad)
    r = say(client, "hi").json()
    assert r["error"] and chat.PHONE in r["reply"]


def test_short_wait_is_retried(tmp_path):
    client, sent = site(tmp_path, httpx.Response(429, headers={"retry-after": "0.01"}), answer("hi"))
    assert say(client, "hi").json()["reply"] == "hi" and len(sent) == 2


def test_rejected_key_is_not_saved_or_shown(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(groq_chat, "KEY_FILE", tmp_path / "key")
    monkeypatch.setattr(groq_chat.getpass, "getpass", lambda _: "secret-abc")
    status = [401]
    monkeypatch.setattr(groq_chat.httpx, "get", lambda *a, **k: httpx.Response(status[0], json={"data": [{"id": groq_chat.MODEL}]}))
    with pytest.raises(SystemExit) as e:
        groq_chat.main()
    assert "secret-abc" not in str(e.value) and not (tmp_path / "key").exists()
    status[0] = 200
    groq_chat.main()
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert groq_chat.key() == "secret-abc" and (tmp_path / "key").stat().st_mode & 0o777 == 0o600
    assert "secret-abc" not in capsys.readouterr().out
