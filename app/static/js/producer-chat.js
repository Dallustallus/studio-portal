/* Full-page producer chat (/chat) — ChatGPT-style; history kept in sessionStorage. */
(() => {
  const { esc, api, formatMd, copyText, toast } = Studio;
  const $ = (s, el = document) => el.querySelector(s);
  const page = $("#chatPage");
  if (!page) return;

  const STORE_KEY = "studio.producerChat.v1";
  const log = $("#chatLog"), input = $("#chatInput"), trackSel = $("#chatTrack");
  const empty = $("#chatEmpty");
  let busy = false;
  /** @type {{ role: string, text: string, citations?: any[], unsourced?: boolean }[]} */
  let messages = [];

  const loadStore = () => {
    try {
      const raw = sessionStorage.getItem(STORE_KEY);
      if (!raw) return { messages: [], track_id: "" };
      const data = JSON.parse(raw);
      return {
        messages: Array.isArray(data.messages) ? data.messages : [],
        track_id: data.track_id != null ? String(data.track_id) : "",
      };
    } catch (_) {
      return { messages: [], track_id: "" };
    }
  };

  const saveStore = () => {
    try {
      sessionStorage.setItem(STORE_KEY, JSON.stringify({
        messages,
        track_id: trackSel.value || "",
      }));
    } catch (_) { /* quota / private mode */ }
  };

  const safeHttp = (url) => {
    try {
      const u = new URL(url);
      return (u.protocol === "http:" || u.protocol === "https:") ? u.href : "";
    } catch (_) {
      return "";
    }
  };

  const citeHtml = (citations) => (citations || []).map((c) => {
    const title = `${esc(c.plugin ? c.plugin + " — " : "")}${esc(c.manual)}`;
    const href = safeHttp(c.url);
    const src = href
      ? `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${title}</a>`
      : `${title}${c.page ? ` p.${esc(String(c.page))}` : ""}`;
    return `<li><b>[${c.n}]</b> ${src} — <span class="muted">${esc(c.excerpt)}</span></li>`;
  }).join("");

  const wireCopy = (el, text) => {
    el.querySelector(".chat-copy")?.addEventListener("click", async () => {
      try {
        await copyText(text || "");
        toast("Copied");
      } catch (_) {
        toast("Couldn't copy", true);
      }
    });
  };

  const paintAssistant = (el, msg) => {
    el.classList.remove("thinking");
    let meta = "";
    if (msg.unsourced) {
      meta = `<span class="muted">General / unsourced advice — check manuals when it matters.</span>`;
    }
    const cites = citeHtml(msg.citations);
    el.innerHTML = `<div class="chat-bubble-body">${formatMd(msg.text)}`
      + (cites ? `<ol class="ask-cites">${cites}</ol>` : "")
      + (meta ? `<div class="chat-meta">${meta}</div>` : "")
      + `</div><div class="chat-actions"><button type="button" class="btn sm chat-copy">Copy</button></div>`;
    wireCopy(el, msg.text);
  };

  const addBubble = (role, html, { thinking = false } = {}) => {
    if (empty) empty.hidden = true;
    const el = document.createElement("div");
    el.className = `chat-bubble ${role}` + (thinking ? " thinking" : "");
    el.innerHTML = html;
    log.appendChild(el);
    log.scrollTop = log.scrollHeight;
    return el;
  };

  const restoreMessages = () => {
    const stored = loadStore();
    messages = stored.messages.filter((m) => m && (m.role === "user" || m.role === "assistant") && m.text);
    if (!messages.length) return stored.track_id;
    if (empty) empty.hidden = true;
    for (const msg of messages) {
      if (msg.role === "user") {
        addBubble("user", `<p>${esc(msg.text)}</p>`);
      } else {
        const el = addBubble("assistant", "");
        paintAssistant(el, msg);
      }
    }
    log.scrollTop = log.scrollHeight;
    return stored.track_id;
  };

  const loadTracks = async (preferTrack) => {
    const prev = preferTrack || trackSel.value;
    try {
      const r = await api("GET", "/api/assistant");
      if (!r.enabled) {
        $("#chatHint").textContent = "Assistant is off — enable it in Settings → Assistant, then ask here.";
      } else if (r.web_search) {
        $("#chatHint").textContent =
          "Uses your catalogue, optional track context, indexed manuals, and public web search. Cite [n] when sources apply.";
      } else {
        $("#chatHint").textContent =
          "Uses your catalogue, optional track context, and indexed manuals. Cite [n] when manuals apply.";
      }
    } catch (_) { /* ignore */ }
    let tracks = [];
    try {
      tracks = await api("GET", "/api/tracks/recent");
    } catch (_) {
      tracks = [];
    }
    const opts = [`<option value="">None</option>`];
    for (const t of tracks) {
      const label = (t.project ? `${t.project} — ` : "") + t.title;
      opts.push(`<option value="${t.id}">${esc(label)}</option>`);
    }
    trackSel.innerHTML = opts.join("");
    let prefer = "";
    if (Studio.timer?.running?.track_id) prefer = String(Studio.timer.running.track_id);
    else if (prev) prefer = String(prev);
    else {
      const m = location.search.match(/[?&]track=(\d+)/);
      if (m) prefer = m[1];
    }
    if (prefer && [...trackSel.options].some((o) => o.value === prefer)) trackSel.value = prefer;
  };

  trackSel?.addEventListener("change", saveStore);

  $("#chatForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = input.value.trim();
    if (!q || busy) return;
    busy = true;
    $("#chatSend").disabled = true;
    messages.push({ role: "user", text: q });
    saveStore();
    addBubble("user", `<p>${esc(q)}</p>`);
    input.value = "";
    fitInput();
    const thinking = addBubble(
      "assistant",
      `<p class="muted chat-thinking-label">Thinking<span class="chat-dots" aria-hidden="true"><i></i><i></i><i></i></span></p>`,
      { thinking: true },
    );
    try {
      const body = { question: q, stream: true };
      const tid = trackSel.value;
      if (tid) body.track_id = +tid;
      const res = await fetch("/api/assistant/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        let err = `Request failed (${res.status})`;
        try { const j = await res.json(); if (j.error) err = j.error; } catch (_) { /* */ }
        toast(err, true);
        throw new Error(err);
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      let text = "";
      let citations = [];
      let unsourced = true;
      thinking.classList.remove("thinking");
      thinking.innerHTML = `<div class="chat-bubble-body"><p class="chat-stream"></p></div>`;
      const live = thinking.querySelector(".chat-stream");
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() || "";
        for (const block of parts) {
          const line = block.split("\n").find((l) => l.startsWith("data:"));
          if (!line) continue;
          let ev;
          try { ev = JSON.parse(line.slice(5).trim()); } catch (_) { continue; }
          if (ev.error) {
            toast(ev.error, true);
            throw new Error(ev.error);
          }
          if (ev.citations) citations = ev.citations;
          if (ev.delta) {
            text += ev.delta;
            live.textContent = text;
            log.scrollTop = log.scrollHeight;
          }
          if (ev.done) {
            text = ev.answer || text;
            citations = ev.citations || citations;
            unsourced = !!ev.unsourced;
          }
        }
      }
      const msg = { role: "assistant", text, citations, unsourced };
      messages.push(msg);
      saveStore();
      paintAssistant(thinking, msg);
    } catch (_) {
      thinking.remove();
      // Keep the user question in the log / session so leaving and returning still shows it.
    } finally {
      busy = false;
      $("#chatSend").disabled = false;
      input.focus();
      log.scrollTop = log.scrollHeight;
    }
  });

  input?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("#chatForm").requestSubmit();
    }
  });

  const fitInput = () => {
    if (!input) return;
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 160) + "px";
  };
  input?.addEventListener("input", fitInput);

  const savedTrack = restoreMessages();
  loadTracks(savedTrack).then(() => { input?.focus(); fitInput(); });
})();
