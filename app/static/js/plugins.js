/* Plug-in catalogue: client-side faceted search, grouping, cards + detail drawer. */
(() => {
  const { esc, api, toast, openModal, askConfirm, indexStatusHtml } = Studio;
  const $ = (s, r = document) => r.querySelector(s);
  const svg = (path, size = 18) =>
    `<svg class="icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
  const STAR = svg('<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.2l-5.6 3 1.1-6.2L3 9.6l6.2-.9z"/>', 16);
  const CHEV = svg('<path d="m6 9 6 6 6-6"/>', 16);
  const ICON_X = svg('<path d="M18 6 6 18M6 6l12 12"/>');
  const ICON_SAVE = svg('<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/>');
  const ICON_TRASH = svg('<path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6"/>');

  let all = [];
  const F = {
    q: CATALOGUE.q || "", kind: CATALOGUE.kind || "", fav: !!CATALOGUE.fav, hasImg: false,
    status: "",  // "" | "working" | "failed"
    use: "",     // "" | "used" | "never"
    review: ["retire", "missing"].includes(CATALOGUE.review) ? CATALOGUE.review : "",  // "" | "retire" | "missing"
    tags: new Set(), cats: new Set(), vendors: new Set(), formats: new Set(), colls: new Set(),
  };
  let colls = [];
  let sortBy = localStorage.getItem("cat.sort") || "name";
  let groupBy = localStorage.getItem("cat.group") || "vendor";
  let view = localStorage.getItem("cat.view") || "grid";
  let vendorQ = "";
  const collapsed = new Set();

  const qEl = $("#q"), facetsEl = $("#facets"), resultsEl = $("#results"), resultsWrap = document.querySelector(".results");
  qEl.value = F.q;
  $("#groupBy").value = groupBy;
  $("#sortBy").value = sortBy;

  /* ---------------- data ---------------- */
  const prep = (p) => {
    p._h = [p.name, p.vendor, p.tags.join(" "), p.categories.join(" "), p.description, p.notes, p.kind, (p.presets || []).join(" "), p.fail_note].join(" ").toLowerCase();
    return p;
  };
  async function load() {
    [all, colls] = await Promise.all([api("GET", "/api/plugins"), api("GET", "/api/collections")]);
    all = all.map(prep);
    render();
    if (!all.length) resultsEl.innerHTML = `<div class="empty">Your catalogue is empty.<br><br><a class="btn primary" href="/settings#plugins">Import your Cubase Plug-in report</a></div>`;
  }

  /* ---------------- filtering ---------------- */
  const tokens = () => F.q.toLowerCase().split(/\s+/).filter(Boolean);
  function matches(p, except, toks) {
    if (except !== "kind" && F.kind && p.kind !== F.kind) return false;
    if (F.fav && !p.favourite) return false;
    if (F.hasImg && !p.images.length) return false;
    if (F.status === "working" && !p.enabled) return false;
    if (F.status === "failed" && p.enabled) return false;
    if (F.use === "used" && !p.use_count) return false;
    if (F.use === "never" && p.use_count) return false;
    if (F.review === "retire" && p.keep_status !== "retire") return false;
    if (F.review === "missing" && !p.missing) return false;
    if (except !== "colls" && F.colls.size && !p.collections.some((c) => F.colls.has(String(c)))) return false;
    if (except !== "tags" && F.tags.size && ![...F.tags].every((t) => p.tags.includes(t))) return false;
    if (except !== "cats" && F.cats.size && !p.categories.some((c) => F.cats.has(c))) return false;
    if (except !== "vendors" && F.vendors.size && !F.vendors.has(p.vendor || "Unknown")) return false;
    if (except !== "formats" && F.formats.size && !p.formats.some((f) => F.formats.has(f))) return false;
    return toks.every((t) => p._h.includes(t));
  }
  const score = (p, toks) => {
    if (!toks.length) return 0;
    const n = p.name.toLowerCase();
    return toks.reduce((s, t) => s + (n.startsWith(t) ? 3 : n.includes(t) ? 2 : p.tags.includes(t) ? 1.5 : 0), 0);
  };

  /* ---------------- rendering ---------------- */
  function hue(s) { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 360; return h; }
  function initials(name) {
    const w = name.replace(/[^A-Za-z0-9 ]/g, " ").split(/\s+/).filter(Boolean);
    return (w.length > 1 ? w[0][0] + w[1][0] : (w[0] || "?").slice(0, 2)).toUpperCase();
  }
  function coverStyle(p) {
    if (p.cover) return `style="background-image:url('${esc(p.cover)}')"`;
    const h = hue(p.vendor || p.name);
    return `style="background:linear-gradient(135deg,hsl(${h} 38% 30%),hsl(${(h + 45) % 360} 42% 16%))"`;
  }

  function cardHtml(p) {
    const tags = p.tags.slice(0, 3).map((t) => `<span class="tagchip">${esc(t)}</span>`).join("");
    return `<article class="pcard ${p.enabled ? "" : "failed"} ${p.missing ? "gone" : ""}" data-id="${p.id}">
      <div class="pc-cover ${p.cover ? "img" : ""}" ${coverStyle(p)}>${p.cover ? "" : esc(initials(p.name))}</div>
      <div class="pc-flags">${p.enabled ? "" : `<span class="flag bad" title="${esc(p.fail_note || "Marked as not working")}">Failed</span>`}${p.keep_status === "retire" ? `<span class="flag warn" title="Marked to retire (duplicate / not needed)">Retire</span>` : ""}${p.missing ? `<span class="flag dim" title="Not in your latest Cubase report">Missing</span>` : ""}</div>
      <button class="fav ${p.favourite ? "on" : ""}" data-fav title="Favourite">${STAR}</button>
      <div class="pc-body">
        <div style="min-width:0"><div class="pc-name" title="${esc(p.name)}">${esc(p.name)}</div><div class="pc-vendor">${esc(p.vendor || "Unknown vendor")}</div></div>
        <div class="pc-tags">${p.use_count ? `<span class="tagchip used" title="Used on ${p.use_count} track${p.use_count > 1 ? "s" : ""}">♪ ${p.use_count}</span>` : ""}<span class="tagchip kind">${p.kind === "Instrument" ? "Instrument" : p.kind === "Effect" ? "FX" : esc(p.kind)}</span>${tags}</div>
      </div></article>`;
  }

  function groupsOf(list) {
    const g = new Map();
    const add = (k, p) => { if (!g.has(k)) g.set(k, []); g.get(k).push(p); };
    for (const p of list) {
      if (groupBy === "vendor") add(p.vendor || "Unknown", p);
      else if (groupBy === "kind") add(p.kind === "Effect" ? "Effects" : p.kind === "Instrument" ? "Instruments" : "Other", p);
      else if (groupBy === "category") add(p.categories[0] || "Uncategorised", p);
      else if (groupBy === "function") (p.tags.length ? p.tags : ["untagged"]).forEach((t) => add(t, p));
      else add("All plug-ins", p);
    }
    const entries = [...g.entries()];
    const last = new Set(["Unknown", "Uncategorised", "untagged"]);
    if (groupBy === "function" || groupBy === "kind") entries.sort((a, b) => b[1].length - a[1].length);
    else entries.sort((a, b) => (last.has(a[0]) - last.has(b[0])) || a[0].localeCompare(b[0], undefined, { sensitivity: "base" }));
    return entries;
  }

  function syncFoldControls() {
    const fold = $("#groupFold");
    if (fold) fold.hidden = groupBy === "none";
  }

  function setAllCollapsed(collapse) {
    if (groupBy === "none") return;
    const toks = tokens();
    const list = all.filter((p) => matches(p, null, toks));
    const keys = groupsOf(list).map(([name]) => groupBy + ":" + name);
    if (collapse) keys.forEach((k) => collapsed.add(k));
    else keys.forEach((k) => collapsed.delete(k));
    // update DOM without a full re-filter pass when possible
    resultsEl.querySelectorAll(".group[data-key]").forEach((g) => {
      g.classList.toggle("collapsed", collapse);
    });
  }

  function renderResults() {
    const toks = tokens();
    const list = all.filter((p) => matches(p, null, toks));
    renderActive();
    syncFoldControls();
    $("#resultCount").textContent = `${list.length} OF ${all.length}`;
    resultsWrap.classList.toggle("list", view === "list");
    if (!list.length) { resultsEl.innerHTML = `<div class="empty">No plug-ins match. Try fewer filters or a different word.</div>`; return; }
    const nm = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" });
    const byName = sortBy === "used" ? (a, b) => b.use_count - a.use_count || nm(a, b)
      : sortBy === "recent" ? (a, b) => (b.last_used || "").localeCompare(a.last_used || "") || nm(a, b)
      : sortBy === "rating" ? (a, b) => b.rating - a.rating || nm(a, b)
      : (a, b) => score(b, toks) - score(a, toks) || nm(a, b);
    resultsEl.innerHTML = groupsOf(list).map(([name, items]) => {
      items.sort(byName);
      const key = groupBy + ":" + name;
      return `<div class="group ${collapsed.has(key) ? "collapsed" : ""}" data-key="${esc(key)}">
        ${groupBy === "none" ? "" : `<button class="group-head">${CHEV}<span>${esc(name)}</span><span class="n">${items.length}</span></button>`}
        <div class="cards">${items.map(cardHtml).join("")}</div></div>`;
    }).join("");
  }

  function facetOptions(facetKey, valuesOf) {
    const toks = tokens(), counts = new Map();
    for (const p of all) if (matches(p, facetKey, toks)) for (const v of valuesOf(p)) counts.set(v, (counts.get(v) || 0) + 1);
    for (const v of F[facetKey]) if (!counts.has(v)) counts.set(v, 0);
    return [...counts.entries()];
  }
  const optHtml = (facet, [v, n]) =>
    `<button class="fopt ${F[facet].has(v) ? "on" : ""} ${n === 0 ? "zero" : ""}" data-facet="${facet}" data-v="${esc(v)}"><span class="ellipsis">${esc(v)}</span><span class="n">${n}</span></button>`;

  function collOptions() {
    const toks = tokens(), counts = new Map();
    for (const p of all) if (matches(p, "colls", toks)) for (const c of p.collections) counts.set(String(c), (counts.get(String(c)) || 0) + 1);
    return colls.map((c) => {
      const n = counts.get(String(c.id)) || 0;
      return `<button class="fopt ${F.colls.has(String(c.id)) ? "on" : ""} ${n === 0 ? "zero" : ""}" data-facet="colls" data-v="${c.id}"><span class="ellipsis">${esc(c.name)}</span><span class="n">${n}</span></button>`;
    }).join("");
  }

  function renderFacets() {
    const scrolls = {};
    facetsEl.querySelectorAll(".facet-list").forEach((el) => (scrolls[el.dataset.k] = el.scrollTop));
    const tags = facetOptions("tags", (p) => p.tags).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const cats = facetOptions("cats", (p) => p.categories).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const vendors = facetOptions("vendors", (p) => [p.vendor || "Unknown"]).sort((a, b) => a[0].localeCompare(b[0], undefined, { sensitivity: "base" }));
    const formats = facetOptions("formats", (p) => p.formats).sort();
    facetsEl.innerHTML = `
      <div class="facet"><div class="seg" id="kindSeg">
        <button data-kind="" class="${!F.kind ? "active" : ""}">All</button>
        <button data-kind="Effect" class="${F.kind === "Effect" ? "active" : ""}">Effects</button>
        <button data-kind="Instrument" class="${F.kind === "Instrument" ? "active" : ""}">Instruments</button></div></div>
      <div class="facet"><h4><span>Status</span></h4><div class="seg" id="statusSeg">
        <button data-status="" class="${!F.status ? "active" : ""}" title="Every plug-in">All</button>
        <button data-status="working" class="${F.status === "working" ? "active" : ""}" title="Plug-ins that load and work in Cubase">Working</button>
        <button data-status="failed" class="${F.status === "failed" ? "active" : ""}" title="Plug-ins you've marked as not working">Failed</button></div></div>
      <div class="facet"><h4><span>Usage</span></h4><div class="seg" id="useSeg">
        <button data-use="" class="${!F.use ? "active" : ""}" title="Every plug-in">All</button>
        <button data-use="used" class="${F.use === "used" ? "active" : ""}" title="Plug-ins you've logged on at least one track">Used</button>
        <button data-use="never" class="${F.use === "never" ? "active" : ""}" title="Plug-ins you've never logged on a track">Never</button></div></div>
      <div class="facet"><h4><span>Review</span></h4><div class="seg" id="reviewSeg">
        <button data-review="" class="${!F.review ? "active" : ""}" title="Every plug-in">All</button>
        <button data-review="retire" class="${F.review === "retire" ? "active" : ""}" title="Plug-ins you've marked Retire (duplicates or no longer wanted)">Retire</button>
        <button data-review="missing" class="${F.review === "missing" ? "active" : ""}" title="Plug-ins that were in an earlier Cubase report but not the latest one">Missing</button></div></div>
      ${colls.length ? `<div class="facet"><h4><span>Collection</span></h4><div class="facet-list" data-k="colls">${collOptions()}</div></div>` : ""}
      <div class="facet">
        <label class="toggle-row"><input type="checkbox" id="favOnly" ${F.fav ? "checked" : ""}> Favourites only</label>
        <label class="toggle-row"><input type="checkbox" id="imgOnly" ${F.hasImg ? "checked" : ""}> Has images</label></div>
      <div class="facet"><h4><span>Function</span></h4><div class="facet-list tall" data-k="tags">${tags.map((o) => optHtml("tags", o)).join("") || '<span class="muted">—</span>'}</div></div>
      <div class="facet"><h4><span>Cubase category</span></h4><div class="facet-list" data-k="cats">${cats.map((o) => optHtml("cats", o)).join("") || '<span class="muted">—</span>'}</div></div>
      <div class="facet"><h4><span>Vendor</span></h4>
        <input class="input" id="vendorQ" placeholder="Filter vendors…" value="${esc(vendorQ)}" style="margin-bottom:.4rem;padding:.3rem .5rem;font-size:.82rem">
        <div class="facet-list tall" data-k="vendors">${vendors.map((o) => optHtml("vendors", o)).join("")}</div></div>
      <div class="facet"><h4><span>Format</span></h4><div class="facet-list" data-k="formats">${formats.map((o) => optHtml("formats", o)).join("")}</div></div>`;
    facetsEl.querySelectorAll(".facet-list").forEach((el) => (el.scrollTop = scrolls[el.dataset.k] || 0));
    applyVendorQ();
  }
  function applyVendorQ() {
    const q = vendorQ.toLowerCase();
    facetsEl.querySelectorAll('[data-facet="vendors"]').forEach((b) => (b.style.display = !q || b.dataset.v.toLowerCase().includes(q) ? "" : "none"));
  }

  function renderActive() {
    const chips = [];
    const add = (label, onClear) => chips.push([label, onClear]);
    if (F.kind) add(F.kind === "Effect" ? "Effects" : "Instruments", () => (F.kind = ""));
    if (F.status === "working") add("Working", () => (F.status = ""));
    if (F.status === "failed") add("Failed", () => (F.status = ""));
    if (F.use) add(F.use === "used" ? "Used on tracks" : "Never used", () => (F.use = ""));
    if (F.review) add(F.review === "retire" ? "To retire" : "Missing from Cubase", () => (F.review = ""));
    for (const c of F.colls) add("Collection: " + (colls.find((x) => String(x.id) === c)?.name || c), () => F.colls.delete(c));
    if (F.fav) add("★ Favourites", () => (F.fav = false));
    if (F.hasImg) add("Has images", () => (F.hasImg = false));
    for (const k of ["tags", "cats", "vendors", "formats"]) for (const v of F[k]) add(v, () => F[k].delete(v));
    const el = $("#activeFilters");
    el.innerHTML = chips.map(([l], i) => `<button class="fchip" data-i="${i}">${esc(l)} ✕</button>`).join("") +
      (chips.length ? `<button class="fchip clear" data-clear>Clear all</button>` : "");
    el._chips = chips;
  }

  function render() { renderFacets(); renderResults(); }

  /* ---------------- events ---------------- */
  qEl.addEventListener("input", () => { F.q = qEl.value; render(); });
  $("#groupBy").addEventListener("change", (e) => {
    groupBy = e.target.value;
    localStorage.setItem("cat.group", groupBy);
    renderResults();
  });
  $("#sortBy").addEventListener("change", (e) => {
    sortBy = e.target.value;
    localStorage.setItem("cat.sort", sortBy);
    renderResults();
  });
  $("#collapseAll")?.addEventListener("click", () => setAllCollapsed(true));
  $("#expandAll")?.addEventListener("click", () => setAllCollapsed(false));
  const viewBtns = document.querySelectorAll("#viewToggle button");
  const syncView = () => viewBtns.forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  viewBtns.forEach((b) => b.addEventListener("click", () => { view = b.dataset.view; localStorage.setItem("cat.view", view); syncView(); renderResults(); }));
  syncView();

  facetsEl.addEventListener("click", (e) => {
    const o = e.target.closest(".fopt");
    if (o) { const s = F[o.dataset.facet]; s.has(o.dataset.v) ? s.delete(o.dataset.v) : s.add(o.dataset.v); return render(); }
    const k = e.target.closest("[data-kind]");
    if (k) { F.kind = k.dataset.kind; return render(); }
    const st = e.target.closest("[data-status]");
    if (st) { F.status = st.dataset.status; return render(); }
    const us = e.target.closest("[data-use]");
    if (us) { F.use = us.dataset.use; return render(); }
    const rv = e.target.closest("[data-review]");
    if (rv) { F.review = rv.dataset.review; render(); }
  });
  facetsEl.addEventListener("change", (e) => {
    if (e.target.id === "favOnly") F.fav = e.target.checked;
    if (e.target.id === "imgOnly") F.hasImg = e.target.checked;
    render();
  });
  facetsEl.addEventListener("input", (e) => { if (e.target.id === "vendorQ") { vendorQ = e.target.value; applyVendorQ(); } });

  $("#activeFilters").addEventListener("click", (e) => {
    const el = $("#activeFilters");
    if (e.target.closest("[data-clear]")) {
      F.kind = ""; F.status = ""; F.use = ""; F.review = ""; F.fav = false; F.hasImg = false;
      ["tags", "cats", "vendors", "formats", "colls"].forEach((k) => F[k].clear());
      return render();
    }
    const c = e.target.closest("[data-i]");
    if (c) { el._chips[+c.dataset.i][1](); render(); }
  });

  resultsEl.addEventListener("click", async (e) => {
    const head = e.target.closest(".group-head");
    if (head) { const g = head.parentElement; g.classList.toggle("collapsed"); g.classList.contains("collapsed") ? collapsed.add(g.dataset.key) : collapsed.delete(g.dataset.key); return; }
    const card = e.target.closest(".pcard");
    if (!card) return;
    const p = all.find((x) => x.id === +card.dataset.id);
    if (e.target.closest("[data-fav]")) {
      const updated = await api("PUT", `/api/plugins/${p.id}`, { favourite: !p.favourite });
      Object.assign(p, prep(updated)); return render();
    }
    openDrawer(p.id);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); qEl.focus(); qEl.select(); }
  });

  /* ---------------- add plug-in ---------------- */
  $("#addPlugin").addEventListener("click", () => openModal({
    title: "Add plug-in", saveLabel: "Add",
    html: `<label class="field"><span class="lbl">Name</span><input class="input" name="name"></label>
      <div class="row"><label class="field"><span class="lbl">Vendor</span><input class="input" name="vendor"></label>
      <label class="field"><span class="lbl">Type</span><select class="input" name="kind"><option>Effect</option><option>Instrument</option><option>Other</option></select></label></div>`,
    onSave: async (el) => {
      const v = (n) => el.querySelector(`[name=${n}]`).value;
      if (!v("name").trim()) { toast("Enter a name", true); return false; }
      const p = prep(await api("POST", "/api/plugins", { name: v("name"), vendor: v("vendor"), kind: v("kind") }));
      all.push(p); render(); openDrawer(p.id);
    },
  }));

  /* ---------------- detail drawer ---------------- */
  const drawer = $("#drawer"), back = $("#drawerBack");
  let cur = null, draft = null, imgIdx = 0;

  /* Drag the left edge to resize; remember width. Re-attach after drawer.innerHTML rebuilds. */
  const DRAWER_W_KEY = "plugin-drawer-w";
  const applyDrawerWidth = (px) => {
    const max = Math.min(920, window.innerWidth - 40);
    const w = Math.max(320, Math.min(max, px));
    drawer.style.width = w + "px";
    return w;
  };
  {
    const saved = +localStorage.getItem(DRAWER_W_KEY);
    if (saved) applyDrawerWidth(saved);
  }
  function ensureDrawerResize() {
    let handle = drawer.querySelector(".drawer-resize");
    if (!handle) {
      handle = document.createElement("div");
      handle.className = "drawer-resize";
      handle.title = "Drag to resize";
      drawer.prepend(handle);
    }
    if (handle.dataset.bound) return;
    handle.dataset.bound = "1";
    handle.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      e.stopPropagation();
      handle.classList.add("dragging");
      document.body.classList.add("drawer-resizing");
      const onMove = (ev) => applyDrawerWidth(window.innerWidth - ev.clientX);
      const onUp = () => {
        handle.classList.remove("dragging");
        document.body.classList.remove("drawer-resizing");
        document.removeEventListener("pointermove", onMove);
        document.removeEventListener("pointerup", onUp);
        localStorage.setItem(DRAWER_W_KEY, String(parseInt(drawer.style.width, 10) || 0));
      };
      document.addEventListener("pointermove", onMove);
      document.addEventListener("pointerup", onUp);
      onMove(e);
    });
  }
  ensureDrawerResize();

  let onDrawerKey = null;
  let closingTimer = null;
  let stopManualPollFn = null;

  function closeDrawer() {
    if (!drawer.classList.contains("open") && !cur) return;
    closeLightbox();
    if (stopManualPollFn) { stopManualPollFn(); stopManualPollFn = null; }
    drawer.classList.remove("open");
    back.classList.remove("open");
    cur = draft = null;
    document.removeEventListener("paste", onPaste);
    if (onDrawerKey) {
      document.removeEventListener("keydown", onDrawerKey);
      onDrawerKey = null;
    }
    // leave in DOM until the slide finishes, then park with [hidden]
    clearTimeout(closingTimer);
    const done = () => {
      drawer.hidden = back.hidden = true;
      closingTimer = null;
    };
    closingTimer = setTimeout(done, 340);
    drawer.addEventListener("transitionend", function onEnd(e) {
      if (e.propertyName !== "transform") return;
      drawer.removeEventListener("transitionend", onEnd);
      clearTimeout(closingTimer);
      done();
    });
  }
  function showDrawer() {
    clearTimeout(closingTimer);
    closingTimer = null;
    drawer.hidden = back.hidden = false;
    // force layout so the closed transform is applied before we open
    void drawer.offsetWidth;
    drawer.classList.add("open");
    back.classList.add("open");
  }
  back.addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => {
    if (document.querySelector(".confirm-back")) return;
    if (lbOpen) {
      if (e.key === "Escape") { e.preventDefault(); return closeLightbox(); }
      if (e.key === "ArrowLeft") { e.preventDefault(); return lbStep(-1); }
      if (e.key === "ArrowRight") { e.preventDefault(); return lbStep(1); }
      return;
    }
    if (e.key === "Escape" && cur) closeDrawer();
  });

  function chipsEditor(field, suggestions) {
    return `<div class="chips-edit" data-chips="${field}"></div>${suggestions ? `<datalist id="dl-${field}">${suggestions.map((s) => `<option value="${esc(s)}">`).join("")}</datalist>` : ""}`;
  }
  /* Pull any still-typed text out of a chip input into draft[field]. Returns true if something was added. */
  function commitChipInput(field) {
    const input = drawer.querySelector(`[data-chips="${field}"] input`);
    if (!input) return false;
    const v = input.value.replace(/,/g, "").trim();
    input.value = "";
    if (!v) return false;
    if (draft[field].some((x) => x.toLowerCase() === v.toLowerCase())) return false;
    draft[field].push(v);
    return true;
  }
  function drawChips(field) {
    const box = drawer.querySelector(`[data-chips="${field}"]`);
    box.innerHTML = draft[field].map((t, i) => `<span class="tagchip">${esc(t)}<button type="button" data-rm="${i}">✕</button></span>`).join("") +
      `<input list="dl-${field}" placeholder="${field === "tags" ? "type + Enter…" : "type + Enter…"}">`;
    const input = box.querySelector("input");
    const commit = () => {
      if (commitChipInput(field)) {
        drawChips(field);
        drawer.querySelector(`[data-chips="${field}"] input`).focus();
      }
    };
    // Enter / comma — stopPropagation so a parent never treats it as "submit"
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === ",") {
        e.preventDefault();
        e.stopPropagation();
        commit();
      } else if (e.key === "Backspace" && !input.value && draft[field].length) {
        draft[field].pop();
        drawChips(field);
        drawer.querySelector(`[data-chips="${field}"] input`).focus();
      }
    });
    // Datalist pick: 'change' fires when a suggestion is chosen
    input.addEventListener("change", commit);
    // Click-away / Tab: capture the value now (input may be destroyed before a timeout runs)
    input.addEventListener("blur", () => {
      if (!draft) return;
      const pending = input.value.replace(/,/g, "").trim();
      if (!pending) return;
      input.value = "";
      if (!draft[field].some((x) => x.toLowerCase() === pending.toLowerCase())) draft[field].push(pending);
      // redraw on next tick so a ✕ click on a chip can run first
      setTimeout(() => { if (draft && drawer.classList.contains("open")) drawChips(field); }, 0);
    });
    box.querySelectorAll("[data-rm]").forEach((b) => b.addEventListener("click", () => {
      draft[field].splice(+b.dataset.rm, 1);
      drawChips(field);
    }));
  }

  /* ---- lightbox (large image preview) ---- */
  const lb = $("#lightbox"), lbImg = $("#lbImg"), lbCaption = $("#lbCaption");
  const lbPrev = $("#lbPrev"), lbNext = $("#lbNext");
  let lbOpen = false;

  function closeLightbox() {
    if (!lbOpen) return;
    lb.classList.remove("open");
    lbOpen = false;
    setTimeout(() => { if (!lbOpen) lb.hidden = true; }, 200);
  }
  function renderLightbox() {
    const imgs = draft?.images || [];
    const im = imgs[imgIdx];
    if (!im) return closeLightbox();
    lbImg.src = im.url;
    lbImg.alt = draft?.name || "Plug-in screenshot";
    lbCaption.textContent = imgs.length > 1
      ? `${draft.name} — ${imgIdx + 1} of ${imgs.length}`
      : (draft?.name || "");
    lbPrev.hidden = imgs.length < 2;
    lbNext.hidden = imgs.length < 2;
  }
  function openLightbox(at) {
    if (!draft?.images?.length) return;
    if (at != null) imgIdx = at;
    renderLightbox();
    lb.hidden = false;
    requestAnimationFrame(() => lb.classList.add("open"));
    lbOpen = true;
  }
  function lbStep(dir) {
    const n = draft?.images?.length || 0;
    if (n < 2) return;
    imgIdx = (imgIdx + dir + n) % n;
    renderLightbox();
    // keep the drawer gallery in sync if it's open
    if (draft && drawer.classList.contains("open")) drawGallery({ keepLightbox: true });
  }
  lb.addEventListener("click", (e) => {
    // click the dimmed area (not the image / controls) to close
    if (e.target === lb) closeLightbox();
  });
  $("#lbClose").addEventListener("click", (e) => { e.stopPropagation(); closeLightbox(); });
  lbPrev.addEventListener("click", (e) => { e.stopPropagation(); lbStep(-1); });
  lbNext.addEventListener("click", (e) => { e.stopPropagation(); lbStep(1); });

  function drawGallery(opts = {}) {
    const imgs = draft.images;
    if (imgIdx >= imgs.length) imgIdx = Math.max(0, imgs.length - 1);
    const main = imgs[imgIdx];
    const h = hue(draft.vendor || draft.name);
    $("#gal").innerHTML = `
      <div class="gallery-main ${main ? "has-img" : ""}" title="${main ? "Click to enlarge" : ""}" style="${main ? `background-image:url('${esc(main.url)}');background-color:#0006` : `background:linear-gradient(135deg,hsl(${h} 38% 30%),hsl(${(h + 45) % 360} 42% 16%))`}">${main ? "" : esc(initials(draft.name))}</div>
      <div class="gallery-thumbs">${imgs.map((im, i) => `<div class="thumb ${i === imgIdx ? "on" : ""}" data-i="${i}" style="background-image:url('${esc(im.url)}')" title="${i === 0 ? "Cover image" : "Preview"}"><button type="button" data-delimg="${im.id}" title="Delete image">✕</button></div>`).join("")}</div>
      ${imgs.length > 1 && imgIdx > 0 ? `<button class="btn sm" type="button" id="setCover">Use as cover</button>` : ""}
      <div class="dropzone" id="drop">Drop, click or <b>paste</b> screenshots here to add images</div>
      <input type="file" id="fileIn" accept="image/*" multiple hidden>`;
    const gal = $("#gal");
    const mainEl = gal.querySelector(".gallery-main.has-img");
    if (mainEl) mainEl.addEventListener("click", () => openLightbox(imgIdx));
    gal.querySelectorAll(".thumb").forEach((t) => t.addEventListener("click", (e) => {
      const del = e.target.closest("[data-delimg]");
      if (del) return removeImage(+del.dataset.delimg);
      imgIdx = +t.dataset.i;
      drawGallery();
      if (lbOpen) renderLightbox();
    }));
    // double-click a thumb to open large view immediately
    gal.querySelectorAll(".thumb").forEach((t) => t.addEventListener("dblclick", (e) => {
      if (e.target.closest("[data-delimg]")) return;
      openLightbox(+t.dataset.i);
    }));
    const sc = $("#setCover");
    if (sc) sc.addEventListener("click", async () => { setImages(await api("POST", `/api/plugin-images/${imgs[imgIdx].id}/cover`)); imgIdx = 0; drawGallery(); });
    const drop = $("#drop"), fin = $("#fileIn");
    drop.addEventListener("click", () => fin.click());
    fin.addEventListener("change", () => upload([...fin.files]));
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload([...e.dataTransfer.files]); });
    if (lbOpen && !opts.keepLightbox) renderLightbox();
  }
  function setImages(updated) {
    draft.images = updated.images; draft.cover = updated.cover;
    cur.images = updated.images; cur.cover = updated.cover; renderResults();
  }
  async function upload(files) {
    files = files.filter((f) => f.type.startsWith("image/"));
    if (!files.length) return toast("Those aren't images", true);
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f, f.name || "pasted.png"));
    setImages(await api("POST", `/api/plugins/${cur.id}/images`, fd));
    imgIdx = draft.images.length - 1; drawGallery(); toast("Image added");
  }
  async function removeImage(id) {
    const ok = await askConfirm({
      title: "Delete image?",
      message: "This removes the screenshot from the catalogue. You can always upload it again.",
      confirmLabel: "Delete image",
    });
    if (!ok) return;
    setImages(await api("DELETE", `/api/plugin-images/${id}`)); drawGallery();
  }
  function onPaste(e) {
    const files = [...(e.clipboardData?.files || [])].filter((f) => f.type.startsWith("image/"));
    if (files.length) { e.preventDefault(); upload(files); }
  }

  function stars() {
    return `<span class="stars">${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-star="${n}" class="${n <= draft.rating ? "on" : ""}" title="${n} star${n > 1 ? "s" : ""}">${STAR}</button>`).join("")}</span>`;
  }

  function licBadge() {
    const r = draft?.licence_renewal;
    if (!r) return "";
    const days = Math.round((new Date(r) - new Date(new Date().toDateString())) / 864e5);
    return days < 0 ? `<span class="sec-badge bad">renewal overdue</span>` : days <= 60 ? `<span class="sec-badge warn">renewal in ${days} day${days === 1 ? "" : "s"}</span>` : "";
  }

  async function fetchDetails() {
    const url = drawer.querySelector("[name=website]").value.trim();
    if (!url) return toast("Add the plug-in's website first", true);
    const btn = drawer.querySelector("#fetchInfo");
    btn.disabled = true; btn.textContent = "Fetching…";
    let info;
    try { info = await api("POST", `/api/plugins/${cur.id}/fetch-info`, { url }); }
    catch (_) { return; }
    finally { btn.disabled = false; btn.textContent = "Fetch details"; }
    const haveDesc = !!drawer.querySelector("[name=description]").value.trim();
    openModal({
      title: "Details from the website", width: 560, saveLabel: "Use selected",
      html: `<p class="muted" style="margin-top:0;word-break:break-all">${esc(info.url)}</p>
        ${info.title ? `<p><b>${esc(info.title)}</b></p>` : ""}
        ${info.description ? `<label class="check-row"><input type="checkbox" name="useDesc" ${haveDesc ? "" : "checked"}> Use this description ${haveDesc ? `<span class="muted">(replaces what you have now)</span>` : ""}</label>
          <textarea class="input" name="desc" rows="6">${esc(info.description)}</textarea>` : ""}
        ${info.image ? `<label class="check-row" style="margin-top:.9rem"><input type="checkbox" name="useImg" checked> Add this image to the gallery</label>
          <img class="fetch-img" src="${esc(info.image)}" alt="" referrerpolicy="no-referrer">` : ""}
        <p class="muted" style="font-size:.78rem">Nothing is changed until you choose. The description fills the form; press Save to keep it.</p>`,
      onSave: async (el) => {
        const q = (n) => el.querySelector(`[name=${n}]`);
        if (!q("useDesc")?.checked && !q("useImg")?.checked) return true;
        if (q("useDesc")?.checked) {
          const ta = drawer.querySelector("[name=description]");
          ta.value = q("desc").value; ta.dispatchEvent(new Event("input"));
        }
        if (q("useImg")?.checked) {
          setImages(await api("POST", `/api/plugins/${cur.id}/fetch-image`, { url: info.image }));
          imgIdx = draft.images.length - 1; drawGallery();
        }
        toast(q("useDesc")?.checked ? "Description filled in — press Save to keep it" : "Image added");
      },
    });
  }

  function openDrawer(id) {
    cur = all.find((p) => p.id === id);
    draft = JSON.parse(JSON.stringify(cur)); delete draft._h; imgIdx = 0;
    const allTags = [...new Set(all.flatMap((p) => p.tags))].sort();
    const allCats = [...new Set(all.flatMap((p) => p.categories))].sort();
    drawer.innerHTML = `
      <div class="dr-head">
        <h3 class="ellipsis">${esc(cur.name)}</h3>
        <button class="icon-btn" id="drFav" title="Favourite">${STAR}</button>
        <button class="icon-btn danger" id="drDelete" title="Delete plug-in">${ICON_TRASH}</button>
        <button class="icon-btn save" id="drSave" title="Save">${ICON_SAVE}</button>
        <button class="icon-btn" id="drClose" title="Close" aria-label="Close">${ICON_X}</button>
      </div>
      <div class="dr-body">
        <div id="gal"></div>
        <div style="margin-top:1rem">
          <div class="row"><label class="field"><span class="lbl">Name</span><input class="input" name="name" value="${esc(draft.name)}"></label>
            <label class="field"><span class="lbl">Vendor</span><input class="input" name="vendor" value="${esc(draft.vendor)}"></label></div>
          <div class="row"><label class="field"><span class="lbl">Type</span><select class="input" name="kind">
              ${["Effect", "Instrument", "Other"].map((k) => `<option ${k === draft.kind ? "selected" : ""}>${k}</option>`).join("")}</select></label>
            <div class="field"><span class="lbl" style="display:block;font-size:.72rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:700;margin-bottom:.3rem">Rating</span><div id="rating">${stars()}</div></div></div>
          <div class="status-row">
            <div>
              <div class="status-label">Working in Cubase</div>
              <div class="status-hint" id="statusHint">${draft.enabled ? "Enabled — loads and works." : "Failed — mark plug-ins that won't load or misbehave."}</div>
            </div>
            <label class="switch" title="Toggle working / failed">
              <input type="checkbox" id="enabledSwitch" ${draft.enabled ? "checked" : ""}>
              <span class="slider"></span>
            </label>
          </div>
          <div id="failBox" ${draft.enabled ? "hidden" : ""}>
            <label class="field"><span class="lbl">What goes wrong?</span><textarea class="input" name="fail_note" rows="2" maxlength="1000" placeholder="e.g. Crashes when inserted on a group channel">${esc(draft.fail_note || "")}</textarea></label>
          </div>
          <div class="field"><span class="lbl" style="display:block;font-size:.72rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:700;margin-bottom:.3rem">Keep or retire <span style="text-transform:none;letter-spacing:0;font-weight:400">— for sorting out duplicates</span></span>
            <div class="seg" id="keepSeg">${[["", "Undecided"], ["keep", "Keep"], ["retire", "Retire"]].map(([v, l]) => `<button type="button" data-keep="${v}" class="${draft.keep_status === v ? "active" : ""}">${l}</button>`).join("")}</div></div>
          <div class="field"><span class="lbl" style="display:block;font-size:.72rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:700;margin-bottom:.3rem">Function tags</span>${chipsEditor("tags", allTags)}</div>
          <div class="field"><span class="lbl" style="display:block;font-size:.72rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:700;margin-bottom:.3rem">Categories</span>${chipsEditor("categories", allCats)}</div>
          <label class="field"><span class="lbl">Description</span><textarea class="input growable" name="description" rows="6" placeholder="What is it good for?">${esc(draft.description)}</textarea></label>
          <label class="field"><span class="lbl">My notes</span><textarea class="input growable" name="notes" rows="4" placeholder="Favourite presets, quirks, settings that work…">${esc(draft.notes)}</textarea></label>
          <div class="field"><span class="lbl">Website</span>
            <div class="with-btn"><input class="input" name="website" value="${esc(draft.website)}" placeholder="https://">
              <button type="button" class="btn sm" id="fetchInfo" title="Look up the description and a preview image from this web page">Fetch details</button></div></div>
          <div id="extras"></div>
          <details class="dr-sec" id="manualSec" open><summary>Manuals &amp; Ask</summary>
            <div class="dr-sec-body">
              <p class="muted" style="font-size:.82rem;margin:0 0 .6rem">Attach PDF manuals for this plug-in. With the assistant enabled in Settings, ask questions answered only from those manuals (with page citations).</p>
              <ul class="manual-list" id="manualList"><li class="muted">Loading…</li></ul>
              <div class="file-picker" style="margin:.5rem 0 1rem">
                <input type="file" id="manualFile" accept=".pdf,application/pdf" hidden>
                <button class="btn sm" type="button" id="manualPick">Attach PDF</button>
                <span class="muted" id="manualStatus" style="font-size:.8rem"></span>
              </div>
              <label class="field"><span class="lbl">Ask this plug-in</span>
                <textarea class="input" id="askQ" rows="2" placeholder="e.g. How do I set the mix knob for a short plate?"></textarea></label>
              <div class="btn-row" style="margin-top:.4rem">
                <button class="btn primary sm" type="button" id="askGo">Ask</button>
              </div>
              <div id="askOut" class="ask-out" hidden></div>
            </div></details>
          <details class="dr-sec" id="licSec"><summary>Licence &amp; purchase ${licBadge()}</summary>
            <div class="dr-sec-body">
              <div class="row"><label class="field"><span class="lbl">Licence</span><select class="input" name="licence_type">${["", "Owned", "Subscription", "Free", "Bundle", "Trial"].map((k) => `<option value="${k}" ${k === draft.licence_type ? "selected" : ""}>${k || "—"}</option>`).join("")}</select></label>
                <label class="field"><span class="lbl">Bought from</span><input class="input" name="licence_source" value="${esc(draft.licence_source)}" placeholder="Plugin Boutique, vendor…"></label></div>
              <div class="row"><label class="field" style="flex:0 0 5rem"><span class="lbl">Currency</span><select class="input" name="licence_currency">${["£", "$", "€"].map((k) => `<option ${k === draft.licence_currency ? "selected" : ""}>${k}</option>`).join("")}</select></label>
                <label class="field"><span class="lbl">Price</span><input class="input" name="licence_price" inputmode="decimal" value="${draft.licence_price ?? ""}" placeholder="0.00"></label></div>
              <div class="row"><label class="field"><span class="lbl">Purchased</span><input class="input" type="date" name="licence_date" value="${esc(draft.licence_date)}"></label>
                <label class="field"><span class="lbl">Renewal / update due</span><input class="input" type="date" name="licence_renewal" value="${esc(draft.licence_renewal)}"></label></div>
              <label class="field"><span class="lbl">Serial / licence key</span>
                <div class="with-btn"><input class="input mono-in" name="licence_serial" type="password" autocomplete="off" value="" placeholder="${draft.has_serial ? "Loading…" : "Not stored"}" ${draft.has_serial ? "disabled" : ""}>
                  <button type="button" class="btn sm" id="serialShow">Show</button></div></label>
              <label class="field"><span class="lbl">Licence notes</span><textarea class="input" name="licence_notes" rows="2" placeholder="Account email, upgrade path…">${esc(draft.licence_notes)}</textarea></label>
            </div></details>
          <dl class="meta-grid">
            ${draft.formats.length ? `<dt>Formats</dt><dd>${draft.formats.map(esc).join(", ")}</dd>` : ""}
            ${draft.channels.length ? `<dt>Channels</dt><dd>${draft.channels.map(esc).join(", ")}</dd>` : ""}
            ${draft.version ? `<dt>Version</dt><dd>${esc(draft.version)}</dd>` : ""}
            ${draft.path ? `<dt>Path</dt><dd class="mono">${esc(draft.path)}</dd>` : ""}
            <dt>Source</dt><dd>${draft.source === "cubase" ? "Cubase report" : "Added manually"}</dd>
          </dl>
        </div>
      </div>`;
    ensureDrawerResize();
    showDrawer();
    drawGallery(); drawChips("tags"); drawChips("categories");

    const favBtn = drawer.querySelector("#drFav");
    const syncFav = () => {
      favBtn.style.color = draft.favourite ? "#f5c542" : "";
      const s = favBtn.querySelector("svg");
      if (s) s.style.fill = draft.favourite ? "currentColor" : "none";
    };
    syncFav();
    favBtn.addEventListener("click", () => { draft.favourite = !draft.favourite; syncFav(); });

    const en = drawer.querySelector("#enabledSwitch"), hint = drawer.querySelector("#statusHint");
    const syncEnabled = () => {
      hint.textContent = draft.enabled
        ? "Enabled — loads and works."
        : "Failed — mark plug-ins that won't load or misbehave.";
      drawer.classList.toggle("is-failed", !draft.enabled);
    };
    en.addEventListener("change", () => { draft.enabled = en.checked; syncEnabled(); drawer.querySelector("#failBox").hidden = draft.enabled; });
    syncEnabled();

    drawer.querySelector("#keepSeg").addEventListener("click", (e) => {
      const b = e.target.closest("[data-keep]"); if (!b) return;
      draft.keep_status = b.dataset.keep;
      drawer.querySelectorAll("#keepSeg button").forEach((x) => x.classList.toggle("active", x === b));
    });
    drawer.querySelector("#fetchInfo").addEventListener("click", fetchDetails);

    /* ---- manuals & ask ---- */
    const manualList = drawer.querySelector("#manualList");
    const manualStatus = drawer.querySelector("#manualStatus");
    let manualPoll = null;
    const stopManualPoll = () => { if (manualPoll) { clearInterval(manualPoll); manualPoll = null; } };
    const paintManuals = (list) => {
      if (!list.length) {
        manualList.innerHTML = `<li class="muted">No manuals yet.</li>`;
        return;
      }
      manualList.innerHTML = list.map((m) => {
        const st = indexStatusHtml(m);
        return `<li data-mid="${m.id}"><span class="grow ellipsis" title="${esc(m.original_name)}">${esc(m.original_name)}</span>
          <span class="muted" style="font-size:.75rem">${st}</span>
          <button type="button" class="btn sm danger" data-del-manual>Remove</button></li>`;
      }).join("");
    };
    const loadManuals = async () => {
      const list = await api("GET", `/api/plugins/${cur.id}/manuals`);
      paintManuals(list);
      const pending = list.some((m) => m.status === "pending");
      if (pending && !manualPoll) {
        manualPoll = setInterval(async () => {
          if (!drawer.classList.contains("open") || !cur) { stopManualPoll(); return; }
          try {
            const again = await api("GET", `/api/plugins/${cur.id}/manuals`);
            paintManuals(again);
            if (!again.some((m) => m.status === "pending")) stopManualPoll();
          } catch (_) { stopManualPoll(); }
        }, 2000);
      }
      if (!pending) stopManualPoll();
      return list;
    };
    loadManuals().catch(() => { manualList.innerHTML = `<li class="muted">Couldn’t load manuals.</li>`; });
    drawer.querySelector("#manualPick").addEventListener("click", () => drawer.querySelector("#manualFile").click());
    drawer.querySelector("#manualFile").addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      e.target.value = "";
      if (!f) return;
      manualStatus.textContent = "Uploading…";
      try {
        const fd = new FormData();
        fd.append("file", f);
        await api("POST", `/api/plugins/${cur.id}/manuals`, fd);
        manualStatus.textContent = "Uploaded — indexing…";
        toast("Manual attached");
        await loadManuals();
      } catch (_) {
        manualStatus.textContent = "";
      }
    });
    manualList.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-del-manual]");
      if (!btn) return;
      const li = btn.closest("[data-mid]");
      const ok = await Studio.askConfirm({
        title: "Remove manual?",
        message: "Delete this PDF and its search index from the portal (not from your disk elsewhere).",
        confirmLabel: "Remove",
      });
      if (!ok) return;
      const res = await api("DELETE", `/api/plugin-manuals/${li.dataset.mid}`);
      Studio.offerUndo(res);
      await loadManuals();
    });
    drawer.querySelector("#askGo").addEventListener("click", async () => {
      const q = drawer.querySelector("#askQ").value.trim();
      if (!q) return toast("Type a question first", true);
      const out = drawer.querySelector("#askOut");
      const btn = drawer.querySelector("#askGo");
      btn.disabled = true;
      out.hidden = false;
      out.innerHTML = `<p class="muted">Thinking…</p>`;
      try {
        const r = await api("POST", `/api/plugins/${cur.id}/ask`, { question: q });
        const cites = (r.citations || []).map((c) =>
          `<li><b>[${c.n}]</b> ${esc(c.manual)} p.${c.page} — <span class="muted">${esc(c.excerpt)}</span></li>`
        ).join("");
        out.innerHTML = `<div class="ask-answer">${Studio.formatMd(r.answer)}</div>
          ${cites ? `<ol class="ask-cites">${cites}</ol>` : ""}
          ${r.unsourced ? `<p class="muted" style="font-size:.8rem;margin:.5rem 0 0">No citation markers in the answer — treat as general / check the manuals.</p>` : ""}
          <div class="chat-actions"><button type="button" class="btn sm chat-copy">Copy</button></div>`;
        out.querySelector(".chat-copy")?.addEventListener("click", async () => {
          try {
            await Studio.copyText(r.answer || "");
            toast("Copied");
          } catch (_) {
            toast("Couldn't copy", true);
          }
        });
      } catch (_) {
        out.innerHTML = "";
        out.hidden = true;
      } finally {
        btn.disabled = false;
      }
    });
    stopManualPollFn = stopManualPoll;

    // licence serial: fetched on demand, saved only if you touch it
    const serialEl = drawer.querySelector("[name=licence_serial]");
    let serialDirty = false;
    serialEl.addEventListener("input", () => (serialDirty = true));
    drawer.querySelector("#serialShow").addEventListener("click", (e) => {
      serialEl.type = serialEl.type === "password" ? "text" : "password";
      e.target.textContent = serialEl.type === "password" ? "Show" : "Hide";
    });
    if (draft.has_serial) {
      const forId = cur.id;
      api("GET", `/api/plugins/${forId}/serial`).then((r) => {
        if (!cur || cur.id !== forId) return;
        serialEl.value = r.serial; serialEl.disabled = false; serialEl.placeholder = "Not stored"; serialDirty = false;
      }).catch(() => {});
    }
    window.PluginExtras.mount(drawer.querySelector("#extras"), cur, {
      collections: colls,
      onCollections: (list) => { colls = list; },
      onChange: (patch) => { Object.assign(cur, patch); prep(cur); render(); },
    });

    drawer.querySelector("#rating").addEventListener("click", (e) => {
      const b = e.target.closest("[data-star]"); if (!b) return;
      const n = +b.dataset.star; draft.rating = draft.rating === n ? 0 : n;
      drawer.querySelector("#rating").innerHTML = stars();
    });

    drawer.querySelector("#drClose").addEventListener("click", (e) => { e.stopPropagation(); closeDrawer(); });

    drawer.querySelector("#drDelete").addEventListener("click", async (e) => {
      e.stopPropagation();
      const ok = await askConfirm({
        title: "Delete plug-in?",
        message: `Remove “${cur.name}” from the catalogue? It stays installed on disk — only this catalogue entry is deleted.`,
        confirmLabel: "Delete plug-in",
      });
      if (!ok) return;
      const res = await api("DELETE", `/api/plugins/${cur.id}`);
      all = all.filter((p) => p !== cur);
      closeDrawer();
      render();
      Studio.offerUndo(res);
    });

    const saveBtn = drawer.querySelector("#drSave");
    const savePlugin = async () => {
      commitChipInput("tags");
      commitChipInput("categories");
      const v = (n) => drawer.querySelector(`[name=${n}]`).value;
      if (!v("name").trim()) return toast("Name can't be empty", true);
      saveBtn.classList.add("busy");
      try {
        const body = {
          name: v("name"), vendor: v("vendor"), kind: v("kind"), description: v("description"), notes: v("notes"),
          website: v("website"), tags: draft.tags, categories: draft.categories, rating: draft.rating,
          favourite: draft.favourite, enabled: draft.enabled, keep_status: draft.keep_status,
          fail_note: draft.enabled ? "" : v("fail_note"),
          licence_type: v("licence_type"), licence_source: v("licence_source"), licence_currency: v("licence_currency"),
          licence_price: v("licence_price"), licence_date: v("licence_date"), licence_renewal: v("licence_renewal"),
          licence_notes: v("licence_notes"),
        };
        if (serialDirty) body.licence_serial = v("licence_serial");
        const updated = await api("PUT", `/api/plugins/${cur.id}`, body);
        Object.assign(cur, prep(updated));
        closeDrawer();
        render();
        toast("Saved");
      } finally {
        saveBtn.classList.remove("busy");
      }
    };
    saveBtn.addEventListener("click", (e) => { e.stopPropagation(); savePlugin(); });

    if (onDrawerKey) document.removeEventListener("keydown", onDrawerKey);
    onDrawerKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s" && cur) {
        e.preventDefault();
        savePlugin();
      }
    };
    document.addEventListener("keydown", onDrawerKey);

    drawer.querySelectorAll("textarea.growable").forEach((ta) => {
      const fit = () => {
        ta.style.height = "auto";
        ta.style.height = Math.max(ta.scrollHeight, ta.name === "description" ? 140 : 96) + "px";
      };
      ta.addEventListener("input", fit);
      fit();
    });
    document.addEventListener("paste", onPaste);
  }

  window.Catalogue = { reload: load, open: openDrawer };
  load().then(() => { if (CATALOGUE.open && all.some((p) => p.id === +CATALOGUE.open)) openDrawer(+CATALOGUE.open); });
})();
