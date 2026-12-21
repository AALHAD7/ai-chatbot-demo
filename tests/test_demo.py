import json
import re
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace as NS

import anthropic
import pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
import app
import chat
import leads
import notify

GOOD = {"name": "Dana Whitlock", "phone": "303-555-0177", "city": "Longmont",
        "service": "Furnace repair, no heat", "urgency": "soon", "notes": ""}



@pytest.fixture(autouse=True)
def no_real_alerts(monkeypatch):
    for name in ("SMTP_HOST", "LEAD_WEBHOOK_URL"):
        monkeypatch.delenv(name, raising=False)


def text(t):
    return NS(stop_reason="end_turn", content=[NS(type="text", text=t)])


def tool(data, name="save_service_request"):
    return NS(stop_reason="tool_use", content=[NS(type="tool_use", id="t1", name=name, input=data)])


class Fake:
    """Stands in for the Claude client and records each request."""
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def site(tmp_path, *replies):
    fake = Fake(*replies)
    return TestClient(app.create_app(fake, tmp_path / "leads.db")), fake


def say(client, message, session=None):
    return client.post("/api/chat", json={"message": message, "session": session})


def test_conversation_is_remembered_and_separate(tmp_path):
    client, fake = site(tmp_path, text("one"), text("two"), text("three"))
    first = say(client, "hello").json()
    say(client, "again", first["session"])
    assert len(fake.calls[1]["messages"]) == 3
    other = say(client, "new visitor").json()
    assert other["session"] != first["session"] and len(fake.calls[2]["messages"]) == 1


def test_made_up_session_id_is_replaced(tmp_path):
    client, _ = site(tmp_path, text("hi"))
    assert say(client, "x", "guessed").json()["session"] != "guessed"


def test_request_is_saved(tmp_path):
    client, _ = site(tmp_path, tool(GOOD), text("Sent."))
    assert say(client, "book me").json()["request_saved"] is True
    row = sqlite3.connect(tmp_path / "leads.db").execute("SELECT name, phone FROM leads").fetchall()
    assert row == [("Dana Whitlock", "(303) 555-0177")]


@pytest.mark.parametrize("bad", [{"phone": "555-01"}, {"name": " "}, {"urgency": "now"}, {"city": None}])
def test_bad_request_goes_back_to_claude(tmp_path, bad):
    client, fake = site(tmp_path, tool({**GOOD, **bad}), text("Could you check that?"))
    assert say(client, "book me").json()["request_saved"] is False
    assert fake.calls[1]["messages"][-1]["content"][0]["is_error"] is True


def test_second_save_updates(tmp_path):
    db = tmp_path / "x.db"
    leads.save("s", GOOD, db)
    leads.save("s", {**GOOD, "city": "Boulder"}, db)
    assert sqlite3.connect(db).execute("SELECT city FROM leads").fetchall() == [("Boulder",)]


@pytest.mark.parametrize("failure", [
    anthropic.AnthropicError("offline"), TypeError("no credentials"),
    NS(stop_reason="refusal", content=[]), NS(stop_reason="max_tokens", content=[])])
def test_failure_gives_phone_number_and_keeps_history(tmp_path, failure):
    client, fake = site(tmp_path, text("ok"), failure, text("back"))
    sid = say(client, "one").json()["session"]
    failed = say(client, "two", sid).json()
    assert failed["error"] and chat.PHONE in failed["reply"]
    assert say(client, "three", sid).json()["reply"] == "back"
    assert len(fake.calls[2]["messages"]) == 3


def test_safety_message_shows_even_when_claude_is_down(tmp_path):
    client, fake = site(tmp_path)
    check = lambda m: client.post("/api/safety", json={"message": m}).json()["safety"]
    assert "leave the building" in check("I smell gas in the kitchen")
    assert check("What does a repair cost?") is None
    assert not fake.calls


@pytest.mark.parametrize("message,expected", [
    ("there's a gas smell", True), ("smells like gas", True), ("rotten egg smell", True),
    ("my CO alarm is going off", True), ("carbon monoxide detector beeping", True),
    ("do you fix gas furnaces?", False), ("I'm in Boulder, CO", False), ("what does it cost?", False)])
def test_danger_words(message, expected):
    assert chat.is_danger(message) is expected


def test_limits(tmp_path):
    client, fake = site(tmp_path, *[text("ok")] * 20)
    assert say(client, "").status_code == 400
    assert say(client, "x" * 1001).status_code == 400
    assert client.post("/api/chat", content=b"[]").status_code == 400
    assert client.post("/api/chat", content=b"x" * 9000).status_code == 413
    assert not fake.calls
    assert [say(client, "hi").status_code for _ in range(10)][-1] == 429


def test_site_and_assistant_agree():
    page = (ROOT / "public/index.html").read_text()
    facts = (ROOT / "business.md").read_text()
    for value in set(re.findall(r"\$\d+|\d+%|\d+:\d\d [AP]M", page)):
        assert value in facts, value
    for source in (page, facts, (ROOT / "public/chat.js").read_text()):
        assert chat.PHONE in source


def test_private_files_are_not_served(tmp_path):
    client, _ = site(tmp_path)
    assert client.get("/").status_code == 200
    for path in ("/business.md", "/app.py", "/data/leads.db", "/..%2fapp.py"):
        assert client.get(path).status_code == 404


def alert(db):
    return sqlite3.connect(db).execute("SELECT alert FROM leads").fetchone()[0]


@pytest.fixture
def mail(monkeypatch):
    """Stands in for the mail server. Records the steps and the message."""
    steps = []

    class SMTP:
        def __init__(self, host, port, **kw): steps.append((host, port))
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, context): steps.append("tls")
        def login(self, user, password): steps.append("login")
        def send_message(self, m): steps.append(m)

    monkeypatch.setattr(notify.smtplib, "SMTP", SMTP)
    for k, v in {"SMTP_HOST": "mail.test", "SMTP_USER": "a@site.test", "SMTP_PASSWORD": "x",
                 "ALERT_TO": "office@site.test"}.items():
        monkeypatch.setenv(k, v)
    return steps


@pytest.fixture
def hook(monkeypatch):
    """A real local web server standing in for the Google Sheet."""
    seen = NS(bodies=[], answer={"ok": True})

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(seen.answer).encode())

        def log_message(self, *a): pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("LEAD_WEBHOOK_URL", f"http://127.0.0.1:{server.server_port}/")
    monkeypatch.setenv("LEAD_WEBHOOK_SECRET", "s3")
    yield seen
    server.shutdown()
    server.server_close()


def test_chat_request_reaches_email_and_sheet(tmp_path, mail, hook):
    client, _ = site(tmp_path, tool(GOOD), text("Sent."))
    sid = say(client, "book me").json()["session"]
    for _ in range(100):
        if alert(tmp_path / "leads.db") != "pending":
            break
        time.sleep(0.05)
    assert alert(tmp_path / "leads.db") == "sent"
    assert mail[:3] == [("mail.test", 587), "tls", "login"]
    assert "(303) 555-0177" in mail[3].get_content() and mail[3]["To"] == "office@site.test"
    body = hook.bodies[0]
    assert body["name"] == "Dana Whitlock" and body["secret"] == "s3" and sid not in str(body)


def test_line_breaks_cannot_add_email_headers(tmp_path, mail):
    leads.save("s", {**GOOD, "name": "Dana\r\nBcc: x@evil.test"}, tmp_path / "x.db")
    assert notify.deliver("s", tmp_path / "x.db") == "sent"
    assert mail[-1]["Bcc"] is None and "\n" not in mail[-1]["Subject"]


def test_failed_alert_keeps_request_and_can_be_retried(tmp_path, mail, hook):
    db = tmp_path / "x.db"
    leads.save("s", GOOD, db)
    hook.answer = {"ok": False}
    assert notify.deliver("s", db) == "FAILED: webhook"
    assert mail[-1]["Subject"].startswith("New request")
    assert leads.unsent(db) == ["s"]
    hook.answer = {"ok": True}
    assert notify.deliver("s", db) == "sent" and leads.unsent(db) == []


def test_update_sends_again_with_same_sheet_id(tmp_path, mail, hook):
    db = tmp_path / "x.db"
    for city in ("Longmont", "Boulder"):
        leads.save("s", {**GOOD, "city": city}, db)
        notify.deliver("s", db)
    assert mail[-1]["Subject"].startswith("Updated request")
    assert hook.bodies[0]["id"] == hook.bodies[1]["id"] and hook.bodies[1]["city"] == "Boulder"


def test_webhook_must_use_https(tmp_path, monkeypatch):
    monkeypatch.setenv("LEAD_WEBHOOK_URL", "http://example.com/")
    monkeypatch.setenv("LEAD_WEBHOOK_SECRET", "x")
    leads.save("s", GOOD, tmp_path / "x.db")
    assert notify.deliver("s", tmp_path / "x.db") == "FAILED: webhook"


def test_nothing_is_sent_when_not_set_up(tmp_path):
    leads.save("s", GOOD, tmp_path / "x.db")
    assert notify.deliver("s", tmp_path / "x.db") == "not set up"
