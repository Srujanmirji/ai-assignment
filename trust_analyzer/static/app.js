const log = document.getElementById("log");
const form = document.getElementById("chat");
const input = document.getElementById("input");
const sessionId = crypto.randomUUID();

function add(role, text) {
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  el.textContent = text;
  log.appendChild(el);
  log.scrollTop = log.scrollHeight;
  return el;
}

function renderBot(el, text, report) {
  el.textContent = "";
  if (report) {
    const badge = document.createElement("span");
    badge.className = "grade";
    const tone = report.score >= 80 ? "var(--pass)" : report.score >= 50 ? "var(--partial)" : "var(--fail)";
    badge.style.background = tone;
    badge.textContent = `Grade ${report.grade} · ${report.score}/100`;
    el.appendChild(badge);
  }
  const body = document.createElement("div");
  body.textContent = text.replace(/\*\*/g, "");
  el.appendChild(body);
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  add("user", message);
  const pending = add("bot", "Scanning…");
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, message }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    renderBot(pending, data.reply, data.report);
  } catch (err) {
    renderBot(pending, `Something went wrong: ${err.message}`);
  }
  log.scrollTop = log.scrollHeight;
});

document.querySelectorAll(".chip").forEach((chip) =>
  chip.addEventListener("click", () => { input.value = chip.dataset.fill; input.focus(); })
);

add("bot", "Hi. Send me a website and I'll check how trustworthy it looks.");
