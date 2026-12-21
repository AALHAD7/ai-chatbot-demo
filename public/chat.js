// Chat widget. Messages are added with textContent, so replies can never inject HTML.
const el = (tag, props = {}, ...kids) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids);
  return node;
};
const icon = name => el("i", { className: `icon ${name}` });

const toggle = el("button", { type: "button", className: "btn primary chat-toggle" }, icon("bubble"), "Chat with us");
const closeBtn = el("button", { type: "button", ariaLabel: "Close chat" }, icon("close"));
const log = el("div", { className: "log", role: "log", tabIndex: 0, ariaLabel: "Conversation" });
const quick = el("div", { className: "quick" });
const input = el("textarea", { rows: 1, maxLength: 1000, placeholder: "Type your message", ariaLabel: "Your message" });
const send = el("button", { type: "submit", ariaLabel: "Send message" }, icon("send"));
const form = el("form", {}, input, send);
const title = el("h2", { id: "chat-title", textContent: "Ask Summit Ridge" });
const panel = el("section", { className: "chat", hidden: true, role: "dialog" },
  el("header", {}, el("div", {}, title, el("p", {}, "AI assistant. For emergencies, call ", el("span", { textContent: "(303) 555-0142" }), ".")), closeBtn),
  log, quick, form);
panel.setAttribute("aria-labelledby", "chat-title");
document.body.append(toggle, panel);

let session = null, busy = false, opener = toggle;

function add(text, kind = "") {
  const node = el("div", { className: `msg ${kind}`, textContent: text });
  log.append(node);
  log.scrollTop = log.scrollHeight;
  return node;
}

function open(from) {
  opener = from;
  panel.hidden = false;
  toggle.hidden = true;
  input.focus();
}
function close() {
  panel.hidden = true;
  toggle.hidden = false;
  (opener.isConnected ? opener : toggle).focus();
}

const post = (path, body) => fetch(path, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
}).then(res => res.json());

async function ask(text) {
  text = text.trim();
  if (!text || busy) return;
  busy = send.disabled = true;
  quick.hidden = true;
  add(text, "you");
  const wait = el("div", { className: "msg wait", ariaLabel: "Writing a reply" }, el("b"), el("b"), el("b"));
  log.append(wait);
  log.scrollTop = log.scrollHeight;
  // The gas and carbon monoxide warning has its own request, so it doesn't wait for the AI.
  let danger = false;
  post("/api/safety", { message: text }).then(({ safety }) => {
    if (!safety) return;
    danger = true;
    const note = add(safety, "safety");
    if (wait.isConnected) wait.before(note);
  }).catch(() => {});
  let data;
  try {
    data = await post("/api/chat", { message: text, session });
  } catch {
    data = { reply: "The connection dropped. Please try again, or call (303) 555-0142.", error: true };
  }
  wait.remove();
  session = data.session ?? session;
  if (!(danger && data.error)) add(data.reply);
  if (data.request_saved) add("Request sent to the office", "sent");
  busy = send.disabled = false;
  if (!panel.hidden) input.focus();
}

add("Hi, I'm the AI assistant for Summit Ridge. I can answer questions about prices and services, or send a visit request to the office.");
add("This is a demo for a fictional company. Please use made-up contact details, and call 911 in a real emergency.");
for (const text of ["My furnace stopped working", "What does a repair cost?", "I'd like a free estimate"])
  quick.append(el("button", { type: "button", textContent: text, onclick: () => ask(text) }));

toggle.onclick = () => open(toggle);
closeBtn.onclick = close;
panel.onkeydown = e => { if (e.key === "Escape") close(); };
form.onsubmit = e => { e.preventDefault(); if (busy) return; const text = input.value; input.value = ""; ask(text); };
input.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } };
for (const button of document.querySelectorAll("[data-open-chat]"))
  button.onclick = () => { open(button); if (button.dataset.openChat) ask(button.dataset.openChat); };
