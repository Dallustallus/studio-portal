/* Global search palette (Ctrl+K, or the Search button in the top bar).
   Searches projects, tracks, plug-ins (incl. preset names) and collections, plus quick "go to" links. */
(() => {
  const { esc, api } = Studio;
  const PAGES = [
    ["Home", "/", "home dashboard"],
    ["Projects & Tracks", "/projects/", "board kanban tracks"],
    ["Plug-in Catalogue", "/plugins/", "plugins vst catalogue"],
    ["Collections", "/plugins/collections", "plugin sets"],
    ["Plug-in Reports", "/plugins/reports", "failed unused imports"],
    ["Activity", "/activity", "history log changes"],
    ["Settings", "/settings", "themes stages templates backup export"],
  ];
  let el = null, input, list, items = [], sel = 0, seq = 0, timer;

  function close() { if (el) { el.remove(); el = null; document.removeEventListener("keydown", onKey, true); } }

  function paint() {
    if (!items.length) {
      list.innerHTML = `<div class="pal-empty">${input.value.trim() ? "Nothing found" : "Start typing to search"}</div>`;
      return;
    }
    let last = "", html = "";
    items.forEach((it, i) => {
      if (it.kind !== last) { html += `<div class="pal-head">${esc(it.kind)}</div>`; last = it.kind; }
      html += `<a class="pal-item ${i === sel ? "sel" : ""}" data-i="${i}" href="${esc(it.url)}">
        <span class="pal-title ellipsis">${esc(it.title)}</span><span class="pal-sub ellipsis">${esc(it.sub || "")}</span></a>`;
    });
    list.innerHTML = html;
    const s = list.querySelector(".sel");
    if (s) s.scrollIntoView({ block: "nearest" });
  }

  function pagesFor(q) {
    const toks = q.toLowerCase().split(/\s+/).filter(Boolean);
    return PAGES.filter(([n, , kw]) => !toks.length || toks.every((t) => (n + " " + kw).toLowerCase().includes(t)))
      .map(([title, url]) => ({ kind: "Go to", title, sub: "", url }));
  }

  async function run() {
    const q = input.value.trim();
    const mine = ++seq;
    let found = [];
    if (q) {
      try { found = await (await fetch(`/api/search?q=${encodeURIComponent(q)}`)).json(); } catch (_) { found = []; }
      if (mine !== seq || !el) return;
    }
    const order = ["Go to", "Project", "Track", "Plug-in", "Collection"];
    items = [...pagesFor(q).slice(0, q ? 3 : 99), ...found].sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind));
    sel = 0;
    paint();
  }

  function go(it) { if (it) { close(); location.href = it.url; } }

  function onKey(e) {
    if (!el) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(items.length - 1, sel + 1); paint(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(0, sel - 1); paint(); }
    else if (e.key === "Enter") { e.preventDefault(); go(items[sel]); }
  }

  function open() {
    if (el) { input.focus(); input.select(); return; }
    el = document.createElement("div");
    el.className = "modal-back palette-back";
    el.innerHTML = `<div class="palette" role="dialog" aria-modal="true" aria-label="Search">
      <input class="pal-input" placeholder="Search projects, tracks, plug-ins, collections…" autocomplete="off" spellcheck="false">
      <div class="pal-list"></div>
      <div class="pal-foot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>Esc</kbd> close</span></div></div>`;
    document.body.appendChild(el);
    input = el.querySelector(".pal-input");
    list = el.querySelector(".pal-list");
    el.addEventListener("mousedown", (e) => { if (e.target === el) close(); });
    list.addEventListener("mousemove", (e) => {
      const a = e.target.closest(".pal-item");
      if (a && +a.dataset.i !== sel) { sel = +a.dataset.i; list.querySelector(".sel")?.classList.remove("sel"); a.classList.add("sel"); }
    });
    input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 120); });
    document.addEventListener("keydown", onKey, true);
    input.focus();
    run();
  }

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k") { e.preventDefault(); open(); }
  });
  document.getElementById("searchBtn")?.addEventListener("click", open);
  Studio.openSearch = open;
})();
