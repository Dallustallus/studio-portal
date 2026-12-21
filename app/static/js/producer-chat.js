/* Full-page producer chat (/chat) — ChatGPT-style; history kept in sessionStorage. */
(() => {
  const { esc, api, formatMd, copyText, toast, askConfirm } = Studio;
  const $ = (s, el = document) => el.querySelector(s);
  const page = $("#chatPage");
  if (!page) return;

  const STORE_KEY = "studio.producerChat.v1";
  const log = $("#chatLog"), input = $("#chatInput"), trackSel = $("#chatTrack");
  const versionSel = $("#chatVersion"), compareSel = $("#chatCompare"), trackQ = $("#chatTrackQ"), trackList = $("#chatTrackList");
  const empty = $("#chatEmpty");
  const modelPick = $("#chatModelPick"), modelBtn = $("#chatModelBtn"), modelList = $("#chatModelList");
  const modelLabel = $("#chatModelLabel");
  let busy = false;
  let tracks = [];
  let pickSel = 0;
  let providers = [];
  let activeChatId = "";
  /** @type {{ role: string, text: string, citations?: any[], unsourced?: boolean }[]} */
  let messages = [];

  const loadStore = () => {
    try {
      const raw = sessionStorage.getItem(STORE_KEY);
      if (!raw) return { messages: [], track_id: "", version_id: "", compare_id: "" };
      const data = JSON.parse(raw);
      return {
        messages: Array.isArray(data.messages) ? data.messages : [],
        track_id: data.track_id != null ? String(data.track_id) : "",
        version_id: data.version_id != null ? String(data.version_id) : "",
        compare_id: data.compare_id != null ? String(data.compare_id) : "",
      };
    } catch (_) {
      return { messages: [], track_id: "", version_id: "", compare_id: "" };
    }
  };

  const saveStore = () => {
    try {
      sessionStorage.setItem(STORE_KEY, JSON.stringify({
        messages,
        track_id: trackSel.value || "",
        version_id: versionSel?.value || "",
        compare_id: compareSel?.value || "",
      }));
    } catch (_) { /* quota / private mode */ }
  };

  const trackLabel = (t) => {
    if (!t) return "";
    const bits = [];
    if (t.project) bits.push(t.project);
    bits.push(t.title);
    return bits.join(" — ");
  };

  const selectedTrack = () => tracks.find((t) => String(t.id) === String(trackSel.value)) || null;

  const paintTrackField = () => {
    if (!trackQ) return;
    const t = selectedTrack();
    trackQ.value = t ? trackLabel(t) : "";
    trackQ.placeholder = "Track context";
    $("#chatTrackPick")?.classList.toggle("has-track", !!t);
  };

  const filteredTracks = () => {
    const q = (trackQ?.value || "").trim().toLowerCase();
    const selected = selectedTrack();
    const showingSelected = selected && trackQ && trackQ.value === trackLabel(selected);
    const toks = showingSelected ? [] : q.split(/\s+/).filter(Boolean);
    const none = { id: "", title: "None", project: "", artist: "" };
    const hits = tracks.filter((t) => {
      if (!toks.length) return true;
      const hay = `${t.project || ""} ${t.title || ""} ${t.artist || ""}`.toLowerCase();
      return toks.every((tok) => hay.includes(tok));
    });
    return [none, ...hits];
  };

  const closeTrackList = () => {
    if (!trackList) return;
    trackList.hidden = true;
    trackQ?.setAttribute("aria-expanded", "false");
    $("#chatTrackPick")?.classList.remove("open");
    paintTrackField();
  };

  const paintTrackList = () => {
    if (!trackList) return;
    const items = filteredTracks();
    if (pickSel >= items.length) pickSel = Math.max(0, items.length - 1);
    if (!items.length) {
      trackList.innerHTML = `<div class="chat-track-empty">No matching tracks</div>`;
    } else {
      trackList.innerHTML = items.map((t, i) => {
        const sub = t.id ? [t.artist, t.project].filter(Boolean).join(" · ") : "Chat without a track";
        return `<button type="button" class="chat-track-item ${i === pickSel ? "sel" : ""}" role="option" data-id="${esc(String(t.id))}" data-i="${i}">
          <span>${esc(t.id ? t.title : "None")}</span>${sub ? `<span class="sub">${esc(sub)}</span>` : ""}</button>`;
      }).join("");
    }
    trackList.hidden = false;
    trackQ?.setAttribute("aria-expanded", "true");
    $("#chatTrackPick")?.classList.add("open");
    trackList.querySelector(".sel")?.scrollIntoView({ block: "nearest" });
  };

  const syncChatUrl = () => {
    const params = new URLSearchParams();
    if (trackSel.value) params.set("track", trackSel.value);
    if (trackSel.value && versionSel?.value) params.set("version", versionSel.value);
    if (trackSel.value && compareSel?.value) params.set("compare", compareSel.value);
    const q = params.toString();
    history.replaceState(null, "", q ? `/chat?${q}` : "/chat");
  };

  const chooseTrack = (id) => {
    const next = id ? String(id) : "";
    if (String(trackSel.value) !== next) {
      versionSel.value = "";
      if (compareSel) compareSel.value = "";
    }
    trackSel.value = next;
    saveStore();
    syncChatUrl();
    closeTrackList();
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
    if (!messages.length) return stored;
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
    return stored;
  };

  const selectedProvider = () => providers.find((p) => p.id === activeChatId) || providers[0] || null;

  const modelsCache = {};
  let submenuFor = "";

  const paintModelBtn = () => {
    const p = selectedProvider();
    if (modelLabel) modelLabel.textContent = p ? (p.model || p.name || "Model") : "Model";
    if (modelBtn) modelBtn.title = p ? `${p.name}${p.model ? " — " + p.model : ""}` : "Chat model";
  };

  const closeModelList = () => {
    if (!modelList) return;
    modelList.hidden = true;
    modelPick?.classList.remove("open");
    modelBtn?.setAttribute("aria-expanded", "false");
    submenuFor = "";
  };

  const chatModelIds = (p, ids) => {
    const cur = (p?.model || "").trim();
    const list = Array.isArray(ids) ? ids.slice() : [];
    if (cur && !list.includes(cur)) list.unshift(cur);
    return list.filter((m) => m === cur || !/embed/i.test(m));
  };

  const paintModelChoices = (pid, ids, note) => {
    const sub = modelList?.querySelector(".chat-model-sub");
    if (!sub) return;
    const p = providers.find((x) => x.id === pid);
    const q = (sub.querySelector(".chat-model-filter")?.value || "").trim().toLowerCase();
    const choices = chatModelIds(p, ids).filter((m) => !q || m.toLowerCase().includes(q));
    const list = sub.querySelector(".chat-model-choices");
    if (!list) return;
    if (!choices.length) {
      list.innerHTML = `<div class="chat-track-empty">${esc(note || "No models listed")}</div>`;
    } else {
      list.innerHTML = choices.map((m) =>
        `<button type="button" class="chat-model-choice ${p && p.id === activeChatId && m === p.model ? "sel" : ""}" role="option" data-pid="${esc(pid)}" data-model="${esc(m)}">${esc(m)}</button>`
      ).join("");
    }
    if (note) {
      const hint = sub.querySelector(".chat-model-sub-note");
      if (hint) { hint.hidden = false; hint.textContent = note; }
    }
  };

  const openModelSub = async (pid) => {
    const sub = modelList?.querySelector(".chat-model-sub");
    if (!sub || !pid) return;
    submenuFor = pid;
    modelList.querySelectorAll(".chat-model-item").forEach((el) => {
      el.classList.toggle("open", el.dataset.server === pid);
    });
    sub.hidden = false;
    const p = providers.find((x) => x.id === pid);
    sub.innerHTML = `
      <div class="chat-model-sub-head">${esc(p?.name || pid)}</div>
      <input class="chat-model-filter" type="search" placeholder="Filter models" autocomplete="off" spellcheck="false">
      <div class="chat-model-choices"><div class="chat-track-empty">Loading models…</div></div>
      <div class="chat-model-sub-note muted" hidden></div>`;
    if (modelsCache[pid]) {
      paintModelChoices(pid, modelsCache[pid]);
    }
    try {
      const r = await api("GET", `/api/assistant/providers/${encodeURIComponent(pid)}/models`);
      if (submenuFor !== pid) return;
      modelsCache[pid] = Array.isArray(r.models) ? r.models : [];
      paintModelChoices(pid, modelsCache[pid], r.ok ? "" : (r.message || "Could not list models."));
    } catch (_) {
      if (submenuFor !== pid) return;
      paintModelChoices(pid, p?.model ? [p.model] : [], "Could not list models.");
    }
    sub.querySelector(".chat-model-filter")?.focus();
  };

  const paintModelList = () => {
    if (!modelList) return;
    const groups = [
      ["Local", providers.filter((p) => p.kind !== "cloud")],
      ["Cloud", providers.filter((p) => p.kind === "cloud")],
    ].filter(([, items]) => items.length);
    if (!groups.length) {
      modelList.innerHTML = `<div class="chat-track-empty">Add a chat server in Settings → Assistant</div>`;
    } else {
      modelList.innerHTML = `<div class="chat-model-servers">${groups.map(([label, items]) =>
        `<div class="chat-model-group">${esc(label)}</div>`
        + items.map((p) => `<button type="button" class="chat-model-item ${p.id === activeChatId ? "sel" : ""}" data-server="${esc(p.id)}">
            <span class="chat-model-item-text"><span>${esc(p.name || p.id)}</span>
            <span class="sub">${esc(p.model || "No model chosen")}</span></span>
            <span class="chat-model-caret" aria-hidden="true">›</span>
          </button>`).join("")
      ).join("")}</div><div class="chat-model-sub" hidden></div>`;
    }
    modelList.hidden = false;
    modelPick?.classList.add("open");
    modelBtn?.setAttribute("aria-expanded", "true");
  };

  const chooseModel = async (pid, model) => {
    const p = providers.find((x) => x.id === pid);
    if (!pid || !model) return;
    if (pid === activeChatId && p?.model === model) {
      closeModelList();
      return;
    }
    closeModelList();
    try {
      const r = await api("POST", "/api/assistant/select", { provider_id: pid, model });
      providers = Array.isArray(r.providers) ? r.providers : providers;
      activeChatId = r.active_chat_id || pid;
      const cur = providers.find((x) => x.id === activeChatId);
      if (cur) cur.model = model;
      paintModelBtn();
    } catch (_) { /* toast from api */ }
  };

  const loadTracks = async (stored) => {
    const prev = stored?.track_id || trackSel.value;
    try {
      const r = await api("GET", "/api/assistant");
      providers = Array.isArray(r.providers) ? r.providers : [];
      activeChatId = r.active_chat_id || providers[0]?.id || "";
      paintModelBtn();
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
    try {
      tracks = await api("GET", "/api/tracks/recent");
    } catch (_) {
      tracks = [];
    }
    const params = new URLSearchParams(location.search);
    const urlTrack = params.get("track") || "";
    const urlVersion = params.get("version") || "";
    const urlCompare = params.get("compare") || "";
    let prefer = "";
    if (urlTrack) prefer = urlTrack;
    else if (prev) prefer = String(prev);
    else if (Studio.timer?.running?.track_id) prefer = String(Studio.timer.running.track_id);
    if (prefer && tracks.some((t) => String(t.id) === prefer)) trackSel.value = prefer;
    else trackSel.value = "";
    if (urlTrack && String(trackSel.value) === urlTrack) {
      versionSel.value = urlVersion;
      if (compareSel) compareSel.value = urlCompare;
    } else if (!urlTrack && stored?.version_id && String(trackSel.value) === String(stored.track_id)) {
      versionSel.value = stored.version_id;
      if (compareSel) compareSel.value = stored.compare_id || "";
    } else {
      versionSel.value = "";
      if (compareSel) compareSel.value = "";
    }
    paintTrackField();
    saveStore();
    syncChatUrl();
  };

  const openTrackList = () => { pickSel = 0; paintTrackList(); };
  trackQ?.addEventListener("focus", () => { openTrackList(); trackQ.select(); });
  trackQ?.addEventListener("click", openTrackList);
  trackQ?.addEventListener("input", () => { pickSel = 0; paintTrackList(); });
  trackQ?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      closeTrackList();
      trackQ.blur();
      return;
    }
    if (trackList?.hidden && (e.key === "ArrowDown" || e.key === "Enter")) {
      e.preventDefault();
      pickSel = 0;
      paintTrackList();
      return;
    }
    const items = filteredTracks();
    if (e.key === "ArrowDown") {
      e.preventDefault();
      pickSel = Math.min(items.length - 1, pickSel + 1);
      paintTrackList();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      pickSel = Math.max(0, pickSel - 1);
      paintTrackList();
    } else if (e.key === "Enter") {
      e.preventDefault();
      const hit = items[pickSel];
      if (hit) chooseTrack(hit.id);
    }
  });
  trackList?.addEventListener("mousedown", (e) => {
    const btn = e.target.closest(".chat-track-item");
    if (!btn) return;
    e.preventDefault();
    chooseTrack(btn.dataset.id);
  });
  document.addEventListener("mousedown", (e) => {
    if (!e.target.closest("#chatTrackPick")) closeTrackList();
    if (!e.target.closest("#chatModelPick")) closeModelList();
  });
  modelBtn?.addEventListener("click", (e) => {
    e.preventDefault();
    if (modelList?.hidden) paintModelList();
    else closeModelList();
  });
  modelList?.addEventListener("mousedown", (e) => {
    if (e.target.closest(".chat-model-filter")) return;
    const choice = e.target.closest(".chat-model-choice");
    if (choice) {
      e.preventDefault();
      chooseModel(choice.dataset.pid, choice.dataset.model);
      return;
    }
    const server = e.target.closest(".chat-model-item");
    if (!server) return;
    e.preventDefault();
    openModelSub(server.dataset.server);
  });
  modelList?.addEventListener("mouseover", (e) => {
    const server = e.target.closest(".chat-model-item");
    if (!server || server.dataset.server === submenuFor) return;
    openModelSub(server.dataset.server);
  });
  modelList?.addEventListener("input", (e) => {
    if (!e.target.classList.contains("chat-model-filter") || !submenuFor) return;
    const p = providers.find((x) => x.id === submenuFor);
    paintModelChoices(submenuFor, modelsCache[submenuFor] || (p?.model ? [p.model] : []));
  });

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
      const body = {
        question: q,
        stream: true,
        history: messages.slice(0, -1).map((m) => ({ role: m.role, text: m.text })),
      };
      const tid = trackSel.value;
      if (tid) body.track_id = +tid;
      if (tid && versionSel?.value) body.version_id = +versionSel.value;
      if (tid && compareSel?.value) body.compare_id = +compareSel.value;
      if (activeChatId) body.provider_id = activeChatId;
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
      let live = null;
      const showStream = () => {
        if (live) return live;
        thinking.classList.remove("thinking");
        thinking.innerHTML = `<div class="chat-bubble-body"><p class="chat-stream"></p></div>`;
        live = thinking.querySelector(".chat-stream");
        return live;
      };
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
            if (text) {
              showStream().textContent = text;
              log.scrollTop = log.scrollHeight;
            }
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

  $("#chatNew")?.addEventListener("click", async () => {
    if (busy) return;
    if (messages.length) {
      const ok = await askConfirm({
        title: "Start a new chat?",
        message: "This clears the current conversation. The selected track stays.",
        confirmLabel: "New chat",
      });
      if (!ok) return;
    }
    messages = [];
    saveStore();
    log.querySelectorAll(".chat-bubble").forEach((el) => el.remove());
    if (empty) empty.hidden = false;
    input?.focus();
  });

  const saved = restoreMessages();
  loadTracks(saved).then(() => { input?.focus(); fitInput(); });
})();
