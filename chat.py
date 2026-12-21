"""The website assistant: answers from business.md and records service requests."""
import logging
import os
import re
from pathlib import Path

import anthropic

import leads

log = logging.getLogger("chat")
MODEL = os.environ.get("CHAT_MODEL", "claude-opus-5-5")
FACTS = (Path(__file__).parent / "business.md").read_text()
PHONE = "(303) 555-0142"

SYSTEM = f"""You are the website assistant for Summit Ridge Heating & Air. You are an AI, and you say so if asked. You help visitors with questions about the company and take service requests.

<company_facts>
{FACTS}
</company_facts>

Answer company questions only from the facts above. If the answer isn't there, say you don't know and offer the phone number or a callback. Never invent prices, discounts, appointment times or guarantees, and never agree to a price or term a visitor proposes.

Taking a request: when a visitor wants a visit, estimate or callback, collect their name, phone number, city, what they need and how urgent it is. Ask for whatever is missing in one short message, and don't ask again for things they already told you. As soon as you have all five, call save_service_request right away, without asking the visitor to confirm or add details. 'Urgent' counts as emergency. Only say the request was sent after the tool succeeds. It is a request, not a booked appointment: the office calls back to set a time. Whenever a request is saved with emergency urgency, also tell them to phone now, because the office reads requests only during office hours.

Safety comes first. If someone smells gas, or a carbon monoxide alarm is sounding, or people feel ill near a gas appliance, tell them to leave the building now, not to touch switches or appliances, and to call 911 or the gas utility from outside. Don't troubleshoot and don't take a service request until they are safe. Suggest only the simple checks listed in the facts. Never give instructions for opening equipment, wiring, gas parts or refrigerant.

If a visitor asks for something unrelated to heating, cooling or this company, say briefly what you can help with.

Write like a helpful person at the front desk: plain text with no markdown and no lists, in US English. Answer what was asked in one to three short sentences and leave out extra facts, repeated phone numbers and warnings that don't apply."""

TOOL = {
    "name": "save_service_request",
    "description": "Send a visitor's service request to the office. Call it once the visitor has given "
                   "all the required details. Calling it again in the same chat updates the request.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": list(leads.FIELDS),
        "properties": {
            "name": {"type": "string"},
            "phone": {"type": "string", "description": "10-digit US number"},
            "city": {"type": "string"},
            "service": {"type": "string", "description": "What they need, e.g. 'Furnace repair, no heat'"},
            "urgency": {"type": "string", "enum": list(leads.URGENCY)},
            "notes": {"type": "string", "description": "Other useful details, or an empty string"},
        },
    },
}

SAFETY = ("If you smell gas or a carbon monoxide alarm is sounding, leave the building now. Don't touch "
          "switches or appliances. Call 911 or your gas utility from outside.")
DANGER = re.compile(r"smell\w*\s+(of\s+|like\s+|some\s+|a\s+)?(natural\s+)?gas|gas\s+(smell|leak|odou?r)"
                    r"|rotten\s+eggs?|carbon\s+monoxide|\bco\s+(alarm|detector)", re.I)
UNAVAILABLE = f"Sorry, I can't answer right now. Please call us at {PHONE}."


def is_danger(text):
    """Keyword check, so the safety message shows even if the AI is unavailable."""
    return bool(DANGER.search(text))


class Unavailable(Exception):
    pass


def reply(client, history, session, text, db=None, on_saved=None):
    """Run one visitor turn. Returns (answer, request_saved). A failed turn leaves history unchanged."""
    messages = history + [{"role": "user", "content": text}]
    extra = {}
    if MODEL.startswith("claude-opus"):  # if a safety filter declines, retry on another model
        extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    saved = False
    for _ in range(4):
        try:
            response = client.beta.messages.create(
                model=MODEL, max_tokens=4000, system=SYSTEM, tools=[TOOL], messages=messages,
                output_config={"effort": "low"}, cache_control={"type": "ephemeral"}, **extra)
        except anthropic.RateLimitError as e:
            log.warning("Rate limited: %s", e)
            raise Unavailable from e
        except anthropic.APIStatusError as e:
            log.error("API error %s: %s", e.status_code, e.message)
            raise Unavailable from e
        except (anthropic.AnthropicError, TypeError) as e:  # connection problems, or no credentials
            log.error("Could not reach the AI: %s", e)
            raise Unavailable from e

        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason == "end_turn":
            answer = "\n".join(b.text for b in response.content if b.type == "text").strip()
            if not answer:
                break
            history[:] = messages
            return answer, saved
        if response.stop_reason != "tool_use":
            break
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            result = {"type": "tool_result", "tool_use_id": block.id}
            try:
                if block.name != TOOL["name"]:
                    raise ValueError("Unknown tool")
                row = leads.save(session, block.input, db)
                saved = True
                if on_saved:
                    on_saved(session)
                result["content"] = f"Sent to the office. Callback number: {row['phone']}"
            except ValueError as e:
                result.update(content=str(e), is_error=True)
            results.append(result)
        messages.append({"role": "user", "content": results})
    log.error("Turn ended without an answer (stop_reason=%s)", response.stop_reason)
    raise Unavailable
