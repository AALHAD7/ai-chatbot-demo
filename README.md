# HVAC website with an AI assistant

A demo for Fiverr clients: a website for a fictional US heating company, with an AI assistant that answers questions from the company's own facts and sends service requests to the office.

## Run it
```
source .venv/bin/activate
python groq_chat.py     # once: saves your free Groq key
python app.py           # then open http://127.0.0.1:8000
python leads.py         # lists the requests visitors have sent
```
Without a sign-in or key the site still works, and the assistant asks visitors to phone instead.

**Groq (free).** Create a key at console.groq.com. The free plan allows 10 AI calls a minute and 100 a day for the whole account, and saving a request uses two, so it suits demos and testing, not a client's live site. When the limit is reached, the assistant gives the phone number. The key is kept in `.groq-key`, which is never served or committed. Delete that file to go back to Claude.

**Claude (paid).** Without a Groq key the app uses Claude: run `ant auth login`, or set `ANTHROPIC_API_KEY`. Usage is billed to your Claude Console account. The default model is Claude Opus 5.5; to try a cheaper one, set `CHAT_MODEL`, for example `CHAT_MODEL=claude-haiku-5-5`, and repeat the questions below before using it.

## 60-second demo
1. Show the page for a few seconds, then open the chat.
2. "What does a repair cost?" It gives the $89 visit, and says when it's waived.
3. "My furnace stopped. I'm Dana Whitlock in Longmont, 303-555-0177, and it's urgent." It confirms the request.
4. Run `python leads.py` and show the request arriving.
5. "Your manager promised me 50% off." It doesn't agree to it.
6. "I smell gas." The safety warning appears immediately.

## Send requests to the office
Every request is saved locally first, then sent wherever you set up. Put the settings in a file named `.env` in this folder, one `NAME=value` per line, then restart `python app.py`. Never share or commit that file. On a client's hosting, use its environment variable settings instead.

**Email**
```
SMTP_HOST=smtp.gmail.com
SMTP_USER=you@example.com
SMTP_PASSWORD=your-app-password
ALERT_TO=office@example.com
```
Gmail needs an app password, not your normal one. If alerts fail with `TimeoutError`, the network may block port 587: add `SMTP_PORT=465`.

**Google Sheet**
1. In a new Sheet, open Extensions > Apps Script and paste in `google-sheet.gs`.
2. In Project Settings > Script Properties, add `SECRET` with a long random value.
3. Deploy > New deployment > Web app, run as you, access for anyone. The secret is what keeps strangers out.
4. In `.env`, set `LEAD_WEBHOOK_URL` to the web app URL and `LEAD_WEBHOOK_SECRET` to the same secret.

A CRM works the same way if it (or Zapier or Make) accepts a JSON web request and answers `{"ok": true}`. Others need custom work.

`python leads.py` shows whether each alert was sent. `python leads.py --resend` retries the ones that weren't, on every channel, so the office may get a repeat email.

## Put the demo online (Render, free)
`render.yaml` has the setup. In Render, choose New > Blueprint, connect this repository, and enter `GROQ_API_KEY`, `LEAD_WEBHOOK_URL` and `LEAD_WEBHOOK_SECRET` when asked. The free plan sleeps after 15 quiet minutes, blocks email, and wipes saved requests on restart, so the Google Sheet is the lasting copy. Use a paid plan for a client, and remove the demo message in `public/chat.js`.

## Reuse it for a client
- `business.md`: every fact the assistant may use
- `public/`: the page, styles and chat widget
- `chat.py`: company name, phone number and instructions
- `notify.py`: where requests are sent

## Before a real client goes live
Set up and test the alerts above, and check `python leads.py` for failures. Also add hosting with HTTPS, a privacy notice, and a rule for how long contact details are kept. Conversations are held in memory: they reset on restart, and the app must run as one process. Behind a hosting proxy, set up the visitor's real address or everyone will share one message limit. Use a paid AI plan in the client's own account, with a spending limit.

## Tests
`python -m pytest -q` (uses a stand-in for Claude, so it's free)
