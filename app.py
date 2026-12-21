"""Web server for the demo site and its chat assistant. Run: python app.py"""
import json
import logging
import os
import secrets
import threading
import time
from collections import OrderedDict, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

import chat
import groq_chat
import notify
import settings

MAX_CHARS, MAX_TURNS, MAX_BODY = 1000, 30, 8000
MAX_SESSIONS, SESSION_SECONDS = 500, 3600
PER_MINUTE = 12  # messages per visitor address


class Session:
    def __init__(self):
        self.history, self.turns, self.used, self.lock = [], 0, time.time(), threading.Lock()


def create_app(client=None, db=None):
    sessions, hits = OrderedDict(), defaultdict(deque)
    alerts = ThreadPoolExecutor(1)  # sends alerts in order, without making the visitor wait

    def get_client():
        nonlocal client
        if client is None:
            key = groq_chat.key()
            client = groq_chat.Groq(key) if key else anthropic.Anthropic(timeout=30.0)
        return client

    def find_session(sid):
        now = time.time()
        while sessions and (len(sessions) > MAX_SESSIONS
                            or next(iter(sessions.values())).used < now - SESSION_SECONDS):
            sessions.popitem(last=False)
        if not isinstance(sid, str) or sid not in sessions:
            sid = secrets.token_urlsafe(24)
            sessions[sid] = Session()
        sessions[sid].used = now
        sessions.move_to_end(sid)
        return sid, sessions[sid]

    def limited(address):
        now = time.time()
        if len(hits) > 5000:
            hits.clear()
        recent = hits[address]
        while recent and recent[0] < now - 60:
            recent.popleft()
        recent.append(now)
        return len(recent) > PER_MINUTE

    def answer(sid, session, text):
        with session.lock:
            if session.turns >= MAX_TURNS:
                return {"reply": f"We've covered a lot here. Please call {chat.PHONE} to continue."}
            session.turns += 1
            try:
                reply, saved = chat.reply(get_client(), session.history, sid, text, db,
                                          lambda s: alerts.submit(notify.deliver, s, db))
                return {"reply": reply, "request_saved": saved}
            except (chat.Unavailable, anthropic.AnthropicError):
                return {"reply": chat.UNAVAILABLE, "error": True}

    async def read_message(request):
        """Return (data, text, None), or (None, None, error response)."""
        def fail(reply, status):
            return None, None, JSONResponse({"error": True, "reply": reply}, status)
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                return fail("That message is too long.", 413)
        try:
            data = json.loads(body)
            text = data["message"].strip()
        except (ValueError, KeyError, TypeError, AttributeError):
            return fail("Please type a message.", 400)
        if not text or len(text) > MAX_CHARS:
            return fail(f"Please use 1 to {MAX_CHARS} characters.", 400)
        return data, text, None

    async def post_safety(request):
        """Instant gas and carbon monoxide check that never waits for the AI."""
        _, text, error = await read_message(request)
        return error or JSONResponse({"safety": chat.SAFETY if chat.is_danger(text) else None})

    async def post_chat(request):
        if limited(request.client.host if request.client else "unknown"):
            return JSONResponse({"error": True, "reply": "That's a lot of messages. Please wait a minute."}, 429)
        data, text, error = await read_message(request)
        if error:
            return error
        sid, session = find_session(data.get("session"))
        result = await run_in_threadpool(answer, sid, session, text)
        result["session"] = sid
        return JSONResponse(result)

    return Starlette(routes=[
        Route("/api/safety", post_safety, methods=["POST"]),
        Route("/api/chat", post_chat, methods=["POST"]),
        Mount("/", StaticFiles(directory=Path(__file__).parent / "public", html=True)),
    ])


if __name__ == "__main__":
    import uvicorn
    logging.basicConfig(level=logging.INFO)
    settings.load()
    print(f"Assistant: {groq_chat.MODEL + ' on Groq' if groq_chat.key() else chat.MODEL}")
    # Hosting services such as Render set PORT; on your own computer only you can open the site.
    port = os.environ.get("PORT")
    uvicorn.run(create_app(), host="0.0.0.0" if port else "127.0.0.1", port=int(port or 8000))
