"""Stores service requests in SQLite. `python leads.py` lists them; add --resend to retry failed alerts."""
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

DB = Path(__file__).parent / "data" / "leads.db"
FIELDS = ("name", "phone", "city", "service", "urgency", "notes")
URGENCY = ("emergency", "soon", "flexible")


def connect(path=None):
    path = Path(path or DB)
    path.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE IF NOT EXISTS leads (session TEXT PRIMARY KEY, created TEXT,
        name TEXT, phone TEXT, city TEXT, service TEXT, urgency TEXT, notes TEXT,
        alert TEXT DEFAULT 'pending', updated INTEGER DEFAULT 0)""")
    return con


def save(session, data, path=None):
    """Validate and store one request per chat. A second call in the same chat updates it."""
    if not isinstance(data, dict) or any(not isinstance(data.get(f), str) for f in FIELDS):
        raise ValueError("Every field must be text. Use an empty string for optional notes.")
    row = {f: data[f].strip()[:500] for f in FIELDS}
    missing = [f for f in FIELDS if f != "notes" and not row[f]]
    if missing:
        raise ValueError(f"Missing: {', '.join(missing)}. Ask the visitor.")
    digits = re.sub(r"\D", "", row["phone"])
    if len(digits) == 11 and digits[0] == "1":
        digits = digits[1:]
    if len(digits) != 10:
        raise ValueError("The phone number needs 10 digits. Ask the visitor to check it.")
    row["phone"] = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    if row["urgency"] not in URGENCY:
        raise ValueError(f"urgency must be one of {', '.join(URGENCY)}")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(connect(path)) as con, con:
        con.execute("""INSERT INTO leads (session, created, name, phone, city, service, urgency, notes)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(session) DO UPDATE SET name=excluded.name, phone=excluded.phone,
            city=excluded.city, service=excluded.service, urgency=excluded.urgency,
            notes=excluded.notes, alert='pending', updated=1""", (session, now, *(row[f] for f in FIELDS)))
    return row


def get(session, path=None):
    """Return (request, whether it was changed after it was first saved)."""
    with closing(connect(path)) as con:
        *values, updated = con.execute(f"SELECT {', '.join(FIELDS)}, updated FROM leads WHERE session=?",
                                       (session,)).fetchone()
    return dict(zip(FIELDS, values)), bool(updated)


def set_alert(session, status, path=None):
    with closing(connect(path)) as con, con:
        con.execute("UPDATE leads SET alert=? WHERE session=?", (status, session))


def unsent(path=None):
    with closing(connect(path)) as con:
        return [s for s, in con.execute("SELECT session FROM leads WHERE alert != 'sent' ORDER BY created")]


if __name__ == "__main__":
    if "--resend" in sys.argv:
        import notify
        import settings
        settings.load()
        for session in unsent():
            notify.deliver(session)
    with closing(connect()) as con:
        rows = con.execute("SELECT created, name, phone, city, service, urgency, notes, alert "
                           "FROM leads ORDER BY created DESC").fetchall()
    if not rows:
        print("No service requests yet.")
    for created, name, phone, city, service, urgency, notes, alert in rows:
        print(f"{created[:16]}  [{urgency}]  {name}, {phone}, {city}\n    {service}\n    {notes or '(no notes)'}\n    Alert: {alert}\n")
