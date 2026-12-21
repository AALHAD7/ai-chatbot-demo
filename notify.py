"""Tells the office about a new request by email and/or a webhook such as a Google Sheet.

Nothing is sent unless these environment variables are set, in the shell or in .env:
  Email:   SMTP_HOST, SMTP_USER, SMTP_PASSWORD, ALERT_TO  (optional: SMTP_PORT, ALERT_FROM)
  Webhook: LEAD_WEBHOOK_URL, LEAD_WEBHOOK_SECRET
"""
import hashlib
import json
import logging
import os
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage
from urllib.parse import urlsplit

import leads

log = logging.getLogger("notify")
TIMEOUT = 15


def send_email(row, updated):
    env = os.environ
    message = EmailMessage()
    subject = f"{'Updated' if updated else 'New'} request [{row['urgency']}]: {row['name']}, {row['city']}"
    message["Subject"] = " ".join(subject.split())  # a visitor's line break must not reach a header
    message["From"] = env.get("ALERT_FROM") or env["SMTP_USER"]
    message["To"] = env["ALERT_TO"]
    message.set_content("\n".join(f"{f.capitalize()}: {row[f] or '-'}" for f in leads.FIELDS)
                        + "\n\nSent by the website assistant. Call the customer to set a time.")
    port = int(env.get("SMTP_PORT") or 587)
    context = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(env["SMTP_HOST"], port, timeout=TIMEOUT, context=context)
    else:
        server = smtplib.SMTP(env["SMTP_HOST"], port, timeout=TIMEOUT)
    with server:
        if port != 465:
            server.starttls(context=context)
        server.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
        server.send_message(message)


def send_webhook(row, session):
    url = os.environ["LEAD_WEBHOOK_URL"]
    parts = urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("LEAD_WEBHOOK_URL must start with https://")
    # A hash, so the visitor's private chat id never leaves the server.
    body = {"secret": os.environ["LEAD_WEBHOOK_SECRET"],
            "id": hashlib.sha256(session.encode()).hexdigest()[:16], **row}
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        # Google Apps Script answers 200 even when the script fails, so require an explicit ok.
        if json.loads(response.read(10000)).get("ok") is not True:
            raise ValueError("The webhook did not confirm the request")


def deliver(session, db=None):
    """Send one saved request everywhere that is set up, and record the result. Never raises."""
    row, updated = leads.get(session, db)
    channels = []
    if os.environ.get("SMTP_HOST"):
        channels.append(("email", lambda: send_email(row, updated)))
    if os.environ.get("LEAD_WEBHOOK_URL"):
        channels.append(("webhook", lambda: send_webhook(row, session)))
    failed = []
    for name, send in channels:
        try:
            send()
        except Exception as e:  # any failure must leave the request saved and visible
            log.error("Alert by %s failed (%s). See: python leads.py", name, type(e).__name__)
            failed.append(name)
    status = "not set up" if not channels else f"FAILED: {', '.join(failed)}" if failed else "sent"
    leads.set_alert(session, status, db)
    return status
