/* Project board: kanban (SortableJS) + calendar view of due dates.
   The track editor itself lives in track-modal.js. */
(() => {
  const { esc, api, toast, projectModal, fmtHours, timeAgo } = Studio;

  const ICON = {
    audio: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>',
    comment: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L3 20l1-5.2A8 8 0 1 1 21 12z"/></svg>',
    clock: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
    chevL: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m15 6-6 6 6 6"/></svg>',
    chevR: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m9 6 6 6-6 6"/></svg>',
  };
  const boardEl = document.getElementById("board");
  const calEl = document.getElementById("calendar");
  const countEl = document.getElementById("trackCount");
  const searchEl = document.getElementById("boardSearch");
  const overdueEl = document.getElementById("overdueCount");
  const timeEl = document.getElementById("timeTotal");

  let data = { stages: [], projects: [] };
  let sortables = [];
  let view = localStorage.getItem("boardView") === "calendar" ? "calendar" : "board";
  const today = new Date();
  let cal = { y: today.getFullYear(), m: today.getMonth() };
  const expanded = new Set();       // calendar days showing all their tracks

  /* ---------- date helpers (local time, never UTC, so a track doesn't jump a day) ---------- */
  const pad = (n) => String(n).padStart(2, "0");
  const toIso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const todayIso = () => toIso(new Date());
  const fmtDate = (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { month: "short", day: "numeric" });

  const lastStageId = () => (data.stages.length ? data.stages[data.stages.length - 1].id : null);
  const allTracks = () => data.stages.flatMap((s) => s.tracks);
  const findTrack = (id) => allTracks().find((x) => x.id === id);
  const query = (id) => `?project_id=${id}`;

  async function load() {
    data = await api("GET", "/api/board" + (BOARD.projectId ? query(BOARD.projectId) : ""));
    render();
  }

  function ctx() {
    return { projects: data.projects, stages: data.stages, projectId: BOARD.projectId, onChanged: load };
  }
  const openTrack = (t, stageId, tab) => Studio.trackModal(t, stageId, ctx(), tab);

  /* ---------------- board view ---------------- */
  function cardHtml(t, isFinal) {
    const cl = t.checklist || [];
    const done = cl.filter((c) => c.done).length;
    const pct = cl.length ? Math.round((100 * done) / cl.length) : 0;
    const meta = [];
    if (t.bpm) meta.push(`<span>${t.bpm} BPM</span>`);
    if (t.musical_key) meta.push(`<span>${esc(t.musical_key)}</span>`);
    if (t.genre) meta.push(`<span>${esc(t.genre)}</span>`);
    if (t.latest_lufs != null) meta.push(`<span title="Latest bounce loudness">${Number(t.latest_lufs).toFixed(1)} LUFS</span>`);
    if (t.bounce_width != null) {
      const sp = t.bounce_spectral || {};
      const tip = sp.low != null
        ? `Stereo width · spectral L/M/H ${Math.round(sp.low)}/${Math.round(sp.mid)}/${Math.round(sp.high)}%`
        : "Stereo width from Analyse bounce";
      meta.push(`<span title="${esc(tip)}">W ${Math.round(Number(t.bounce_width) * 100)}%</span>`);
    }
    if (cl.length) meta.push(`<span>${done} out of ${cl.length} complete</span>`);
    if (t.time_seconds >= 60) meta.push(`<span class="tc-time" title="Time logged">${ICON.clock} ${fmtHours(t.time_seconds)}</span>`);
    if (t.cubase_modified) meta.push(`<span title="Cubase project last saved ${esc(t.cubase_modified)}">CPR ${esc(timeAgo(t.cubase_modified))}</span>`);
    let due = "";
    if (t.due_date) {
      const late = !isFinal && t.due_date < todayIso();
      const cls = isFinal ? "ok" : late ? "late" : "";
      due = `<span class="tag-due ${cls}">${isFinal ? "✓ " : late ? "Overdue · " : ""}${fmtDate(t.due_date)}</span>`;
    }
    const icons = [
      t.running ? `<span class="tc-run" title="Timer running"></span>` : "",
      t.open_comments ? `<span class="tc-ico" title="${t.open_comments} open comment${t.open_comments === 1 ? "" : "s"}">${ICON.comment}${t.open_comments}</span>` : "",
      t.audio_count ? `<span class="tc-ico tc-audio" title="${t.audio_count} audio version${t.audio_count === 1 ? "" : "s"}">${ICON.audio}${t.audio_count > 1 ? t.audio_count : ""}</span>` : "",
    ].join("");
    return `
      <article class="tcard" data-id="${t.id}" data-q="${esc((t.title + " " + t.artist + " " + (t.project_name || "") + " " + t.musical_key + " " + (t.genre || "")).toLowerCase())}">
        <div class="tc-top">${t.project_name ? `<i style="background:${esc(t.project_colour)}"></i><span class="ellipsis">${esc(t.project_name)}</span>` : "<span class=\"grow\"></span>"}${icons}</div>
        <div class="tc-title">${esc(t.title)}</div>
        ${t.artist ? `<div class="tc-artist">${esc(t.artist)}</div>` : ""}
        ${cl.length ? `<div class="tc-bar"><i style="width:${pct}%"></i></div>` : ""}
        <div class="tc-meta">${meta.join("")}<span class="sp"></span>
          ${cl.length ? `<span class="pct ${pct === 100 ? "done" : ""}">${pct}%</span>` : ""}${due}</div>
      </article>`;
  }

  function renderBoard() {
    sortables.forEach((s) => s.destroy());
    sortables = [];
    const lastId = lastStageId();
    boardEl.innerHTML = data.stages.map((s) => `
      <section class="col" data-stage="${s.id}">
        <header class="col-head"><i class="sdot" style="background:${esc(s.colour)}"></i><span class="grow ellipsis">${esc(s.name)}</span><span class="n">${s.tracks.length}</span></header>
        <div class="col-body" data-stage="${s.id}">${s.tracks.map((t) => cardHtml(t, s.id === lastId)).join("")}</div>
        <button class="col-add" data-add="${s.id}">+ Add track</button>
      </section>`).join("");

    boardEl.querySelectorAll(".col-body").forEach((el) => {
      sortables.push(Sortable.create(el, {
        group: "tracks", animation: 160, ghostClass: "sortable-ghost",
        chosenClass: "sortable-chosen", dragClass: "sortable-drag",
        delay: 120, delayOnTouchOnly: true, forceFallback: false,
        onEnd: onDrop,
      }));
    });
  }

  /* After a drop, send the full order of the source and destination columns. */
  async function onDrop(evt) {
    const cols = {};
    for (const body of new Set([evt.from, evt.to])) {
      cols[body.dataset.stage] = [...body.querySelectorAll(".tcard")].map((c) => +c.dataset.id);
      body.closest(".col").querySelector(".n").textContent = cols[body.dataset.stage].length;
    }
    try {
      await api("POST", "/api/tracks/reorder", { columns: cols });
      // refresh local data (no re-render, the DOM already shows the new order)
      data = await api("GET", "/api/board" + (BOARD.projectId ? query(BOARD.projectId) : ""));
      paintStats();
    } catch (_) { load(); }
  }

  /* ---------------- calendar view ---------------- */
  const matchesSearch = (t) => {
    const q = searchEl.value.trim().toLowerCase();
    return !q || (t.title + " " + t.artist + " " + (t.project_name || "") + " " + t.musical_key + " " + (t.genre || "")).toLowerCase().includes(q);
  };

  function chipHtml(t, isFinal) {
    const late = !isFinal && t.due_date && t.due_date < todayIso();
    return `<div class="cal-chip ${isFinal ? "final" : ""} ${late ? "late" : ""}" draggable="true" data-id="${t.id}" title="${esc(t.title)}${t.project_name ? " — " + esc(t.project_name) : ""}">
      <i style="background:${esc(t.project_colour || "var(--accent)")}"></i><span class="ellipsis">${esc(t.title)}</span>${isFinal ? "<b>✓</b>" : ""}</div>`;
  }

  function renderCalendar() {
    const lastId = lastStageId();
    const tracks = [];
    for (const s of data.stages) for (const t of s.tracks) tracks.push({ t, final: s.id === lastId });
    const visible = tracks.filter((x) => matchesSearch(x.t));
    const byDate = new Map();
    for (const x of visible) if (x.t.due_date) byDate.set(x.t.due_date, [...(byDate.get(x.t.due_date) || []), x]);

    const first = new Date(cal.y, cal.m, 1);
    const offset = (first.getDay() + 6) % 7;                    // Monday first
    const start = new Date(cal.y, cal.m, 1 - offset);
    const weeks = Math.ceil((offset + new Date(cal.y, cal.m + 1, 0).getDate()) / 7);
    const todayStr = todayIso();

    let cells = "";
    for (let i = 0; i < weeks * 7; i++) {
      const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
      const iso = toIso(d);
      const items = byDate.get(iso) || [];
      const isOpen = expanded.has(iso);
      const shown = isOpen ? items : items.slice(0, 3);
      cells += `
        <div class="cal-cell ${d.getMonth() !== cal.m ? "other" : ""} ${iso === todayStr ? "today" : ""}" data-date="${iso}">
          <div class="cal-day"><span>${d.getDate()}</span></div>
          ${shown.map((x) => chipHtml(x.t, x.final)).join("")}
          ${items.length > 3 ? `<button type="button" class="cal-more" data-more="${iso}">${isOpen ? "Show less" : `+${items.length - 3} more`}</button>` : ""}
        </div>`;
    }

    const open = visible.filter((x) => !x.final);
    const overdue = open.filter((x) => x.t.due_date && x.t.due_date < todayStr).sort((a, b) => a.t.due_date.localeCompare(b.t.due_date));
    const unscheduled = open.filter((x) => !x.t.due_date);
    const side = (title, list, cls, hint) => `
      <div class="cal-side-block ${cls}" ${cls === "unsched" ? 'data-unsched="1"' : ""}>
        <h3>${title} <span class="n">${list.length}</span></h3>
        ${list.length ? list.map((x) => `<div class="cal-side-item">${chipHtml(x.t, false)}${x.t.due_date ? `<span class="muted">${fmtDate(x.t.due_date)}</span>` : ""}</div>`).join("") : `<div class="muted cal-hint">${hint}</div>`}
      </div>`;

    calEl.innerHTML = `
      <div class="cal-main">
        <div class="cal-head">
          <button type="button" class="icon-btn" data-nav="-1" aria-label="Previous month">${ICON.chevL}</button>
          <button type="button" class="icon-btn" data-nav="1" aria-label="Next month">${ICON.chevR}</button>
          <h2>${new Date(cal.y, cal.m, 1).toLocaleDateString("en-GB", { month: "long", year: "numeric" })}</h2>
          <button type="button" class="btn sm" data-nav="today">Today</button>
          <span class="grow"></span>
          <span class="muted cal-tip">Drag a track to another day to change its due date</span>
        </div>
        <div class="cal-grid">
          ${["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((w) => `<div class="cal-dow">${w}</div>`).join("")}
          ${cells}
        </div>
      </div>
      <aside class="cal-side">
        ${side("Overdue", overdue, "overdue", "Nothing overdue")}
        ${side("Unscheduled", unscheduled, "unsched", "Every open track has a due date")}
      </aside>`;
  }

  let dragId = null;
  calEl.addEventListener("dragstart", (e) => {
    const chip = e.target.closest(".cal-chip");
    if (!chip) return;
    dragId = +chip.dataset.id;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", String(dragId));
    chip.classList.add("dragging");
  });
  calEl.addEventListener("dragend", () => {
    dragId = null;
    calEl.querySelectorAll(".dragging,.drop-over").forEach((x) => x.classList.remove("dragging", "drop-over"));
  });
  calEl.addEventListener("dragover", (e) => {
    const target = e.target.closest(".cal-cell, [data-unsched]");
    if (!target || dragId == null) return;
    e.preventDefault();
    calEl.querySelectorAll(".drop-over").forEach((x) => x !== target && x.classList.remove("drop-over"));
    target.classList.add("drop-over");
  });
  calEl.addEventListener("drop", async (e) => {
    const target = e.target.closest(".cal-cell, [data-unsched]");
    if (!target || dragId == null) return;
    e.preventDefault();
    const id = dragId;
    dragId = null;
    const iso = target.dataset.date || "";
    const t = findTrack(id);
    if (!t || t.due_date === iso) { renderCalendar(); return; }
    try {
      await api("PUT", `/api/tracks/${id}`, { due_date: iso });
      t.due_date = iso;
      toast(iso ? `Due ${fmtDate(iso)}` : "Due date cleared");
      if (iso) {                                    // jump the view to the month the track landed in
        const d = new Date(iso + "T00:00:00");
        if (d.getMonth() !== cal.m || d.getFullYear() !== cal.y) { cal = { y: d.getFullYear(), m: d.getMonth() }; }
      }
    } catch (_) { /* toast shown */ }
    render();
  });
  calEl.addEventListener("click", (e) => {
    const nav = e.target.closest("[data-nav]");
    if (nav) {
      if (nav.dataset.nav === "today") cal = { y: today.getFullYear(), m: today.getMonth() };
      else {
        const d = new Date(cal.y, cal.m + +nav.dataset.nav, 1);
        cal = { y: d.getFullYear(), m: d.getMonth() };
      }
      return renderCalendar();
    }
    const more = e.target.closest("[data-more]");
    if (more) {
      const k = more.dataset.more;
      expanded.has(k) ? expanded.delete(k) : expanded.add(k);
      return renderCalendar();
    }
    const chip = e.target.closest(".cal-chip");
    if (chip) openTrack(findTrack(+chip.dataset.id));
  });

  /* ---------------- shared ---------------- */
  function paintStats() {
    const n = data.total;
    countEl.textContent = `${n} TRACK${n === 1 ? "" : "S"}`;
    const last = lastStageId();
    const t0 = todayIso();
    const overdue = data.stages.filter((s) => s.id !== last).flatMap((s) => s.tracks).filter((t) => t.due_date && t.due_date < t0).length;
    overdueEl.hidden = overdue === 0;
    overdueEl.textContent = `${overdue} overdue`;
    timeEl.hidden = !data.time_total;
    timeEl.textContent = `${fmtHours(data.time_total)} logged`;
  }

  function setView(v) {
    view = v;
    localStorage.setItem("boardView", v);
    boardEl.hidden = v !== "board";
    calEl.hidden = v !== "calendar";
    document.querySelectorAll("[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === v));
    if (v === "calendar") renderCalendar();
  }

  function render() {
    paintStats();
    renderBoard();
    if (view === "calendar") renderCalendar();
    applySearch();
  }

  function applySearch() {
    const q = searchEl.value.trim().toLowerCase();
    boardEl.querySelectorAll(".tcard").forEach((c) => { c.style.display = !q || c.dataset.q.includes(q) ? "" : "none"; });
    if (view === "calendar") renderCalendar();
  }

  /* ---------------- events ---------------- */
  boardEl.addEventListener("click", (e) => {
    const add = e.target.closest("[data-add]");
    if (add) return openTrack(null, +add.dataset.add);
    const card = e.target.closest(".tcard");
    if (card) openTrack(findTrack(+card.dataset.id));
  });
  document.getElementById("newTrack").addEventListener("click", () => openTrack(null));
  const ep = document.getElementById("editProject");
  if (ep) ep.addEventListener("click", () => projectModal(BOARD.project));
  searchEl.addEventListener("input", applySearch);
  document.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
  overdueEl.addEventListener("click", () => { cal = { y: today.getFullYear(), m: today.getMonth() }; setView("calendar"); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) && !document.querySelector(".modal-back")) {
      e.preventDefault(); searchEl.focus();
    }
  });

  setView(view);
  load().then(() => {
    // deep link from the timer widget: /projects/3?track=12
    const id = +new URLSearchParams(location.search).get("track");
    if (id) {
      const t = findTrack(id);
      history.replaceState(null, "", location.pathname);
      if (t) openTrack(t, null, "time");
    }
  });

  // Re-read Cubase "last saved" (and board state) while the board sits open.
  setInterval(() => {
    if (document.visibilityState !== "visible") return;
    if (document.querySelector(".modal-back")) return;
    load();
  }, 60_000);
})();
