/* Track editor: a tabbed modal (Details · Audio · Checklist · Credits · Time).
   Studio.trackModal(track | null, stageId, ctx, startTab)
   ctx = { projects, stages, projectId, onChanged() } */
(() => {
  const { esc, api, toast, openModal, askConfirm, fmtHours, fmtHMS, timeAgo } = Studio;

  const PLUS = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>';
  const XICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>';
  const PLAY = '<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>';
  const STOP = '<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="1.5"/></svg>';
  const KEYS = ["C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B"].flatMap((k) => [k, k + "m"]);
  const GENRES = ["Pop", "Rock", "Indie", "Alternative", "Hip-hop", "R&B", "Soul", "Funk", "Electronic", "House", "Techno", "Drum and bass", "Dubstep", "Ambient", "Jazz", "Blues", "Folk", "Country", "Metal", "Punk", "Classical", "Soundtrack"];
  const ROLES = ["Artist", "Featured artist", "Writer", "Composer", "Lyricist", "Producer", "Co-producer", "Mixer", "Mastering", "Recording engineer", "Vocals", "Backing vocals", "Guitar", "Bass", "Keys", "Drums", "Programming", "Strings", "Brass"];

  const TABS = [
    { id: "details", label: "Details" },
    { id: "audio", label: "Audio" },
    { id: "checklist", label: "Checklist" },
    { id: "credits", label: "Credits" },
    { id: "plugins", label: "Plug-ins" },
    { id: "time", label: "Time" },
  ];

  /* clipboard that also works over plain http on the LAN (navigator.clipboard needs https) */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } finally { ta.remove(); }
    return Promise.resolve();
  }

  const fmtIsrc = (v) => {
    const s = String(v || "").replace(/[\s-]/g, "").toUpperCase();
    return /^[A-Z]{2}[A-Z0-9]{3}\d{7}$/.test(s) ? `${s.slice(0, 2)}-${s.slice(2, 5)}-${s.slice(5, 7)}-${s.slice(7)}` : s;
  };
  const isrcOk = (v) => /^[A-Z]{2}[A-Z0-9]{3}\d{7}$/.test(String(v || "").replace(/[\s-]/g, "").toUpperCase());

  async function trackModal(summary, stageId, ctx, startTab) {
    const isNew = !summary;
    let t;
    if (isNew) {
      t = {
        id: null, title: "", artist: "", project_id: ctx.projectId, stage_id: stageId || ctx.stages[0].id,
        bpm: "", musical_key: "", genre: "", due_date: "", notes: "", checklist: [], credits: [], isrc: "",
        cubase_path: "", cubase_modified: "", cubase_auto: false,
        versions: [], comments: [], time_entries: [], time_seconds: 0,
      };
    } else {
      t = await api("GET", `/api/tracks/${summary.id}`);
    }
    let checklist = (t.checklist || []).map((c) => ({ ...c }));
    let credits = (t.credits || []).map((c) => ({ ...c }));
    let plUsed = [];                // plug-ins logged on this track (saved immediately)
    let changed = false;            // audio / comments / time edits are saved immediately
    let panel = null;
    let templates = [];
    let offTimer = null;

    const locked = (what) => `
      <div class="tm-locked">
        <p>Create the track first, then you can ${what}.</p>
        <button type="button" class="btn primary" data-create-now>Create track &amp; continue</button>
      </div>`;

    const m = openModal({
      title: isNew ? "New track" : "Edit track", width: 720,
      html: `
        <div class="tm-tabs" role="tablist">
          ${TABS.map((x) => `<button type="button" class="tm-tab" role="tab" data-tab="${x.id}">${x.label}<span class="tm-badge" data-badge="${x.id}"></span></button>`).join("")}
        </div>
        <div class="tm-panes">

          <section class="tm-pane" data-pane="details">
            <label class="field"><span class="lbl">Title</span><input class="input" name="title" value="${esc(t.title)}" placeholder="Track title"></label>
            <div class="row">
              <label class="field"><span class="lbl">Artist</span><input class="input" name="artist" value="${esc(t.artist)}"></label>
              <label class="field"><span class="lbl">Project</span><select class="input" name="project_id">
                <option value="">— none —</option>
                ${ctx.projects.map((p) => `<option value="${p.id}" ${p.id === t.project_id ? "selected" : ""}>${esc(p.name)}${p.archived ? " (archived)" : ""}</option>`).join("")}</select></label>
            </div>
            <div class="row meta-row">
              <label class="field"><span class="lbl">Stage</span><select class="input" name="stage_id">
                ${ctx.stages.map((s) => `<option value="${s.id}" ${s.id === t.stage_id ? "selected" : ""}>${esc(s.name)}</option>`).join("")}</select></label>
              <label class="field"><span class="lbl">BPM</span><input class="input" type="number" min="20" max="400" name="bpm" value="${t.bpm ?? ""}"></label>
              <label class="field"><span class="lbl">Key</span><input class="input" name="musical_key" list="keys" value="${esc(t.musical_key)}"><datalist id="keys">${KEYS.map((k) => `<option>${k}</option>`).join("")}</datalist></label>
              <label class="field"><span class="lbl">Due</span><input class="input" type="date" name="due_date" value="${esc(t.due_date)}"></label>
            </div>
            <div class="row genre-row">
              <label class="field"><span class="lbl">Genre</span>
                <select class="input" name="genre">
                  <option value="">—</option>
                  ${GENRES.map((g) => `<option value="${esc(g)}"${t.genre === g ? " selected" : ""}>${esc(g)}</option>`).join("")}
                  <option value="Other"${t.genre && !GENRES.includes(t.genre) ? " selected" : ""}>Other</option>
                </select></label>
              <label class="field genre-custom"${t.genre && !GENRES.includes(t.genre) ? "" : " hidden"}>
                <span class="lbl">Other genre</span>
                <input class="input" name="genre_custom" maxlength="40" value="${esc(t.genre && !GENRES.includes(t.genre) ? t.genre : "")}" placeholder="e.g. Synthwave">
              </label>
            </div>

            <div class="tm-label">Cubase project</div>
            <div class="row cubase-row">
              <label class="field" style="flex:2.2"><span class="lbl">File path</span><input class="input" name="cubase_path" value="${esc(t.cubase_path)}" placeholder="D:\\Music\\Neon Provenance\\Midnight v3.cpr" spellcheck="false"></label>
              <label class="field"><span class="lbl">Last saved</span><input class="input" type="date" name="cubase_modified" value="${esc(t.cubase_modified)}" ${t.cubase_auto ? "readonly" : ""}></label>
            </div>
            <div class="cubase-actions">
              <input type="file" id="cbFile" accept=".cpr" hidden>
              <button type="button" class="btn sm" id="cbPick">Choose .cpr</button>
              <button type="button" class="btn sm" id="cbRefresh" title="Re-read the last-saved date from the file">Refresh date</button>
              <span id="cbDesk" hidden>
                <button type="button" class="btn sm" id="cbOpen">Open in Cubase</button>
                <button type="button" class="btn sm" id="cbReveal">Show in Explorer</button>
              </span>
            </div>
            <div class="tm-hint cubase-hint">${t.cubase_auto
              ? `<span class="ok-text">Last saved is read from the file on disk</span>`
              : `Choose the .cpr to set the path and date (the file isn’t uploaded)`}</div>

            <label class="field" style="margin:0"><span class="lbl">Notes</span><textarea class="input" name="notes" rows="4" placeholder="Optional notes…">${esc(t.notes)}</textarea></label>
          </section>

          <section class="tm-pane" data-pane="audio" hidden>
            ${isNew ? locked("drop in audio versions, compare them and leave timestamped comments") : `<div id="audioRoot"></div>`}
          </section>

          <section class="tm-pane" data-pane="checklist" hidden>
            <div class="tm-label tm-label-row"><span>Checklist</span><span class="cl-count" id="clCount"></span></div>
            <div class="cl">
              <div id="cl"></div>
              <div class="cl-row cl-new">
                <button type="button" class="cl-plus" id="clAdd" title="Add to-do" aria-label="Add to-do">${PLUS}</button>
                <input class="cl-text" id="clNew" placeholder="Add a to-do and press Enter…" autocomplete="off">
              </div>
            </div>
            <div class="cl-tools">
              <select class="input sm" id="clTpl" aria-label="Add from template"><option value="">Add items from a template…</option></select>
              <button type="button" class="btn ghost sm" id="clSaveTpl">Save as template</button>
              <button type="button" class="btn ghost sm" id="clClearDone">Remove completed</button>
            </div>
          </section>

          <section class="tm-pane" data-pane="credits" hidden>
            <div class="row">
              <label class="field" style="flex:1.2"><span class="lbl">ISRC</span><input class="input mono" name="isrc" value="${esc(fmtIsrc(t.isrc))}" placeholder="GB-ABC-26-00001" maxlength="17" spellcheck="false"></label>
              <div class="field isrc-note" id="isrcNote"></div>
            </div>
            <div class="tm-label tm-label-row"><span>Credits &amp; splits</span><span class="cl-count" id="crTotal"></span></div>
            <div class="cr-box">
              <div class="cr-head"><span>Name</span><span>Role</span><span>Split</span><span></span></div>
              <div id="crRows"></div>
            </div>
            <datalist id="roles">${ROLES.map((r) => `<option>${r}</option>`).join("")}</datalist>
            <div class="cl-tools">
              <button type="button" class="btn sm" id="crAdd">${PLUS} Add credit</button>
              <button type="button" class="btn ghost sm" id="crCopy">Copy credits as text</button>
            </div>
          </section>

          <section class="tm-pane" data-pane="plugins" hidden>
            ${isNew ? locked("log which plug-ins you used on it") : `<div id="plRoot"><div class="empty">Loading…</div></div>`}
          </section>

          <section class="tm-pane" data-pane="time" hidden>
            ${isNew ? locked("start a timer or log time against it") : `
            <div class="tt-top">
              <div class="tt-clock mono" id="ttClock">0:00:00</div>
              <button type="button" class="btn primary" id="ttToggle">${PLAY} Start timer</button>
              <span class="grow"></span>
              <div class="tt-total"><span>Total time</span><b id="ttTotal">0m</b></div>
            </div>
            <div class="tt-note muted" id="ttNote"></div>
            <div class="tm-label">Add time manually</div>
            <div class="tt-add">
              <input class="input" type="number" id="ttMin" min="1" max="1440" placeholder="Minutes">
              <input class="input" type="date" id="ttDate">
              <input class="input" id="ttText" placeholder="What did you work on? (optional)" maxlength="200">
              <button type="button" class="btn" id="ttAdd">Add</button>
            </div>
            <div class="tm-label tm-label-row"><span>Sessions</span><span class="cl-count" id="ttCount"></span></div>
            <div class="tt-list" id="ttList"></div>`}
          </section>
        </div>`,
      saveLabel: isNew ? "Create track" : "Save",
      onDelete: isNew ? null : async () => {
        if (panel) panel.destroy();
        const res = await api("DELETE", `/api/tracks/${t.id}`);
        changed = false;
        await ctx.onChanged();
        Studio.offerUndo(res);
      },
      deleteLabel: "Delete track",
      deleteTitle: "Delete track?",
      confirmDelete: "This removes the track with all its audio versions, comments and logged time.",
      onSave: async (el) => {
        const body = collect(el);
        if (!body) return false;
        if (panel) panel.stop();
        if (isNew) await api("POST", "/api/tracks", body);
        else await api("PUT", `/api/tracks/${t.id}`, body);
        changed = false;
        await ctx.onChanged();
      },
      onClose: () => {
        if (panel) panel.destroy();
        if (offTimer) offTimer();
        if (changed) ctx.onChanged();
      },
    });

    const box = m.el;
    box.querySelector(".modal").classList.add("track-modal");
    const $ = (s) => box.querySelector(s);
    const field = (n) => box.querySelector(`[name=${n}]`);

    function collect(el) {
      const v = (n) => el.querySelector(`[name=${n}]`).value;
      if (!v("title").trim()) { showTab("details"); toast("Give the track a title", true); el.querySelector("[name=title]").focus(); return null; }
      return {
        title: v("title"), artist: v("artist"), project_id: v("project_id") || null, stage_id: +v("stage_id"),
        bpm: v("bpm") || null, musical_key: v("musical_key"),
        genre: v("genre") === "Other" ? (v("genre_custom") || "Other") : v("genre"),
        due_date: v("due_date"), notes: v("notes"),
        checklist, credits, isrc: v("isrc"), cubase_path: v("cubase_path"), cubase_modified: v("cubase_modified"),
      };
    }

    /* ---------------- tabs ---------------- */
    let tab = null;
    function showTab(id) {
      tab = id;
      box.querySelectorAll(".tm-tab").forEach((b) => {
        const on = b.dataset.tab === id;
        b.classList.toggle("active", on);
        b.setAttribute("aria-selected", on);
      });
      box.querySelectorAll(".tm-pane").forEach((p) => { p.hidden = p.dataset.pane !== id; });
      if (id === "audio" && panel) panel.show();
    }
    box.querySelectorAll(".tm-tab").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
    const genreSel = field("genre");
    const genreCustom = box.querySelector(".genre-custom");
    const syncGenreCustom = () => { if (genreCustom) genreCustom.hidden = genreSel.value !== "Other"; };
    if (genreSel) genreSel.addEventListener("change", syncGenreCustom);
    box.querySelectorAll("[data-create-now]").forEach((b) => b.addEventListener("click", async () => {
      const body = collect(box);
      if (!body) return;
      b.disabled = true;
      try {
        const saved = await api("POST", "/api/tracks", body);
        changed = true;
        m.close();
        trackModal(saved, null, ctx, tab);
      } finally { b.disabled = false; }
    }));

    function badge(id, text) {
      const b = box.querySelector(`[data-badge="${id}"]`);
      if (b) { b.textContent = text || ""; b.hidden = !text; }
    }
    function updateBadges() {
      badge("audio", panel ? String(panel.count || "") : String(t.versions.length || ""));
      const done = checklist.filter((c) => c.done).length;
      badge("checklist", checklist.length ? `${done}/${checklist.length}` : "");
      badge("credits", credits.length ? String(credits.length) : "");
      badge("plugins", plUsed.length ? String(plUsed.length) : "");
      badge("time", t.time_seconds ? fmtHours(t.time_seconds) : "");
    }

    /* ---------------- cubase file helper ---------------- */
    const cbFile = $("#cbFile");
    const setCubaseDate = (iso, fromDisk) => {
      const el = field("cubase_modified");
      if (iso) el.value = iso;
      if (fromDisk) { el.readOnly = true; $(".cubase-hint").innerHTML = `<span class="ok-text">Last saved is read from the file on disk</span>`; }
    };
    const fillEmptyBpm = (bpm) => {
      const el = field("bpm");
      if (!el || !bpm || String(el.value || "").trim()) return false;
      el.value = bpm;
      return true;
    };
    const refreshCubaseDate = async () => {
      const p = field("cubase_path").value.trim();
      if (!p) return toast("No file path set", true);
      const r = await api("GET", `/api/cubase-mtime?path=${encodeURIComponent(p)}`);
      if (!r.exists) return toast("File not found at that path", true);
      setCubaseDate(r.modified, true);
      const filled = fillEmptyBpm(r.bpm);
      const when = new Date(r.modified + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
      toast(filled ? `Last saved ${when}. BPM ${r.bpm} from the Cubase project` : `Last saved ${when}`);
    };
    $("#cbPick").addEventListener("click", () => {
      const d = Studio.desktopApi();
      if (!d) { cbFile.click(); return; }
      d.choose_file("cpr").then((r) => {
        if (!r) return;
        field("cubase_path").value = r.path;
        setCubaseDate(r.modified, true);
        api("GET", `/api/cubase-mtime?path=${encodeURIComponent(r.path)}`).then((info) => {
          const filled = info && info.exists && fillEmptyBpm(info.bpm);
          toast(filled ? `Path set. BPM ${info.bpm} from the Cubase project` : "Path set; the saved date is read from the file");
        }).catch(() => toast("Path set; the saved date is read from the file"));
      });
    });
    $("#cbRefresh").addEventListener("click", () => { refreshCubaseDate(); });
    Studio.desktop((d) => {
      $("#cbDesk").hidden = false;
      const need = () => { const p = field("cubase_path").value.trim(); if (!p) toast("No file path set", true); return p; };
      const report = (r) => { if (r && !r.ok) toast(r.error || "Couldn't do that", true); };
      $("#cbOpen").addEventListener("click", () => { const p = need(); if (p) d.open_path(p).then(report); });
      $("#cbReveal").addEventListener("click", () => { const p = need(); if (p) d.reveal(p).then(report); });
    });
    cbFile.addEventListener("change", () => {
      const f = cbFile.files[0];
      if (!f) return;
      if (!/\.cpr$/i.test(f.name)) toast("That isn't a .cpr file, but its date was used", true);
      if (!field("cubase_path").value.trim()) field("cubase_path").value = f.name;
      if (!field("cubase_modified").readOnly) {
        setCubaseDate(new Date(f.lastModified).toLocaleDateString("sv-SE"), false);
      }
      toast(`Last saved ${new Date(f.lastModified).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}`);
      cbFile.value = "";
    });

    /* ---------------- audio ---------------- */
    if (!isNew) {
      panel = Studio.audioPanel($("#audioRoot"), t, { onChange: () => { changed = true; updateBadges(); } });
    }

    /* ---------------- plug-ins used (saved immediately) ---------------- */
    if (!isNew) {
      const root = $("#plRoot");
      let names = [];
      const label = (n) => `${n.name} — ${n.vendor || "Unknown vendor"}`;
      const drawPl = () => {
        const used = new Set(plUsed.map((u) => u.plugin_id));
        const free = names.filter((n) => !used.has(n.id));
        root.innerHTML = `
          <div class="pl-panel">
            <div class="tm-label tm-label-row"><span>Plug-ins used on this track</span><span class="cl-count">${plUsed.length || ""}</span></div>
            ${plUsed.length ? `<ul class="plain-list pl-used">${plUsed.map((u) => `<li data-u="${u.id}">
              <div class="pl-thumb" ${u.cover ? `style="background-image:url('${esc(u.cover)}')"` : ""}></div>
              <div class="grow"><a href="/plugins/?open=${u.plugin_id}" target="_blank" rel="noopener"><b>${esc(u.plugin)}</b></a> <span class="muted">· ${esc(u.vendor || "Unknown vendor")}</span>
                <input class="input slim" data-note value="${esc(u.note)}" placeholder="How you used it (optional)" maxlength="300"></div>
              <button type="button" class="icon-btn" data-rm title="Remove">${XICON}</button></li>`).join("")}</ul>`
              : `<p class="muted pl-empty">Nothing logged yet. Add the plug-ins you used so you can see later what worked.</p>`}
            <div class="pl-add"><input class="input" id="plPick" list="plNames" placeholder="Add a plug-in — start typing its name…" autocomplete="off">
              <datalist id="plNames">${free.map((n) => `<option value="${esc(label(n))}">`).join("")}</datalist>
              <button type="button" class="btn sm" id="plSuggest" title="Scan the Cubase .cpr for plug-in names">Suggest from .cpr</button></div>
          </div>`;
        updateBadges();
      };
      const reload = async () => { plUsed = await api("GET", `/api/tracks/${t.id}/plugins`); drawPl(); };
      const suggestFromCpr = async () => {
        const path = field("cubase_path").value.trim();
        const btn = root.querySelector("#plSuggest");
        if (btn) btn.disabled = true;
        try {
          const r = await api("POST", `/api/tracks/${t.id}/suggest-plugins`, path ? { path } : {});
          const list = r.suggestions || [];
          if (!list.length) {
            toast("No catalogue plug-ins found in that .cpr (names are only heuristic)");
            return;
          }
          const m = openModal({
            title: "Suggested from Cubase project",
            width: 560,
            saveLabel: "Add selected",
            html: `<p class="muted" style="margin-top:0">Found in <code class="ellipsis" style="display:inline;max-width:100%">${esc(r.path || path)}</code>.
              Tick the ones you actually used — nothing is saved until you confirm. False positives are possible.</p>
              <label class="check-row" style="margin-bottom:.5rem"><input type="checkbox" id="sgAll" checked> <span>Select all</span></label>
              <ul class="plain-list pl-suggest">${list.map((s) => `<li>
                <label class="check-row"><input type="checkbox" data-sg="${s.id}" checked>
                  <span class="grow"><b>${esc(s.name)}</b> <span class="muted">· ${esc(s.vendor || "Unknown")}</span>
                    <span class="muted" style="display:block;font-size:.78rem">${esc(s.evidence)} · ${Math.round(s.score * 100)}%</span></span>
                </label></li>`).join("")}</ul>`,
            onSave: async () => {
              const ids = [...m.el.querySelectorAll("[data-sg]:checked")].map((el) => +el.dataset.sg);
              if (!ids.length) return false;
              for (const id of ids) await api("POST", "/api/usage", { plugin_id: id, track_id: t.id });
              changed = true;
              await reload();
              toast(`Added ${ids.length} plug-in${ids.length === 1 ? "" : "s"}`);
            },
          });
          m.el.querySelector("#sgAll").addEventListener("change", (e) => {
            m.el.querySelectorAll("[data-sg]").forEach((cb) => { cb.checked = e.target.checked; });
          });
        } finally {
          if (btn) btn.disabled = false;
        }
      };
      root.addEventListener("click", async (e) => {
        if (e.target.closest("#plSuggest")) { e.preventDefault(); suggestFromCpr(); return; }
        const rm = e.target.closest("[data-rm]"); if (!rm) return;
        await api("DELETE", `/api/usage/${rm.closest("li").dataset.u}`); changed = true; reload();
      });
      root.addEventListener("change", async (e) => {
        if (e.target.matches("[data-note]")) return api("PUT", `/api/usage/${e.target.closest("li").dataset.u}`, { note: e.target.value });
        if (e.target.id === "plPick") {
          const n = names.find((x) => label(x) === e.target.value.trim());
          if (!n) return;
          await api("POST", "/api/usage", { plugin_id: n.id, track_id: t.id });
          changed = true; await reload(); root.querySelector("#plPick")?.focus();
        }
      });
      root.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); } });
      Promise.all([api("GET", "/api/plugins/names"), api("GET", `/api/tracks/${t.id}/plugins`)]).then(([n, u]) => { names = n; plUsed = u; drawPl(); }).catch(() => {});
    }

    /* ---------------- checklist ---------------- */
    const clEl = $("#cl"), clNew = $("#clNew"), clCount = $("#clCount");
    const updateCount = () => {
      const done = checklist.filter((c) => c.done).length;
      clCount.textContent = checklist.length ? `${done}/${checklist.length}` : "";
      updateBadges();
    };
    const drawCl = () => {
      clEl.innerHTML = checklist.map((c, i) => `
        <div class="cl-row ${c.done ? "done" : ""}">
          <input class="cl-check" type="checkbox" data-i="${i}" ${c.done ? "checked" : ""} aria-label="Done">
          <input class="cl-text" type="text" data-t="${i}" value="${esc(c.text)}" aria-label="To-do">
          <button class="cl-x" type="button" data-x="${i}" title="Remove" aria-label="Remove">${XICON}</button>
        </div>`).join("");
      updateCount();
    };
    clEl.addEventListener("change", (e) => {
      if (e.target.dataset.i !== undefined) {
        checklist[+e.target.dataset.i].done = e.target.checked;
        e.target.closest(".cl-row").classList.toggle("done", e.target.checked);
        updateCount();
      }
    });
    clEl.addEventListener("input", (e) => { if (e.target.dataset.t !== undefined) checklist[+e.target.dataset.t].text = e.target.value; });
    clEl.addEventListener("click", (e) => {
      const x = e.target.closest("[data-x]");
      if (x) { checklist.splice(+x.dataset.x, 1); drawCl(); }
    });
    // Enter inside an existing item jumps to the "add" row instead of saving the whole modal
    clEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.dataset.t !== undefined) { e.preventDefault(); e.stopPropagation(); clNew.focus(); }
    });
    const addItem = () => {
      const text = clNew.value.trim();
      if (text) { checklist.push({ text, done: false }); clNew.value = ""; drawCl(); }
      clNew.focus();
    };
    $("#clAdd").addEventListener("click", addItem);
    clNew.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); addItem(); } });

    $("#clClearDone").addEventListener("click", () => {
      if (!checklist.some((c) => c.done)) return toast("Nothing is ticked yet");
      checklist = checklist.filter((c) => !c.done);
      drawCl();
    });

    // templates
    const tplSel = $("#clTpl");
    const loadTemplates = async () => {
      templates = await api("GET", "/api/templates");
      tplSel.innerHTML = `<option value="">Add items from a template…</option>` +
        templates.map((x) => `<option value="${x.id}">${esc(x.name)} (${x.items.length})</option>`).join("");
    };
    tplSel.addEventListener("change", () => {
      const tpl = templates.find((x) => x.id === +tplSel.value);
      tplSel.value = "";
      if (!tpl) return;
      const have = new Set(checklist.map((c) => c.text.trim().toLowerCase()));
      const fresh = tpl.items.filter((s) => !have.has(s.trim().toLowerCase()));
      fresh.forEach((text) => checklist.push({ text, done: false }));
      drawCl();
      toast(fresh.length ? `Added ${fresh.length} item${fresh.length === 1 ? "" : "s"} from “${tpl.name}”` : "Those items are already on the list");
    });
    $("#clSaveTpl").addEventListener("click", () => {
      const items = checklist.map((c) => c.text.trim()).filter(Boolean);
      if (!items.length) return toast("Add some to-dos first", true);
      openModal({
        title: "Save as template", width: 420,
        html: `<label class="field" style="margin:0"><span class="lbl">Template name</span><input class="input" name="name" placeholder="e.g. Single release" maxlength="60"></label>
               <p class="muted" style="margin:.75rem 0 0">${items.length} item${items.length === 1 ? "" : "s"} will be saved. Ticks are not saved.</p>`,
        saveLabel: "Save template",
        onSave: async (el) => {
          const name = el.querySelector("[name=name]").value.trim();
          if (!name) { toast("Give the template a name", true); return false; }
          await api("POST", "/api/templates", { name, items });
          await loadTemplates();
          toast("Template saved — manage them in Settings");
        },
      });
    });
    loadTemplates();
    drawCl();

    /* ---------------- credits ---------------- */
    const crRows = $("#crRows");
    const drawCr = () => {
      crRows.innerHTML = credits.map((c, i) => `
        <div class="cr-row">
          <input class="cl-text" data-f="name" data-i="${i}" value="${esc(c.name)}" placeholder="Name" aria-label="Name">
          <input class="cl-text" data-f="role" data-i="${i}" value="${esc(c.role)}" list="roles" placeholder="Role" aria-label="Role">
          <span class="cr-split"><input class="cl-text mono" data-f="split" data-i="${i}" type="number" min="0" max="100" step="0.01" value="${c.split ?? ""}" placeholder="–" aria-label="Split %"><em>%</em></span>
          <button class="cl-x" type="button" data-x="${i}" title="Remove" aria-label="Remove">${XICON}</button>
        </div>`).join("") || `<div class="cr-empty muted">No credits yet. Add the people who wrote, played, produced, mixed or mastered this track.</div>`;
      updateCrTotal();
    };
    const updateCrTotal = () => {
      const withSplit = credits.filter((c) => c.split != null && c.split !== "");
      const el = $("#crTotal");
      if (!withSplit.length) { el.textContent = ""; el.className = "cl-count"; }
      else {
        const sum = Math.round(withSplit.reduce((a, c) => a + Number(c.split), 0) * 100) / 100;
        el.textContent = `Splits total ${sum}%`;
        el.className = "cl-count " + (sum === 100 ? "ok-text" : "warn-text");
        el.title = sum === 100 ? "" : "Splits normally add up to 100%";
      }
      updateBadges();
    };
    crRows.addEventListener("input", (e) => {
      const i = e.target.dataset.i;
      if (i === undefined) return;
      const f = e.target.dataset.f;
      credits[+i][f] = f === "split" ? (e.target.value === "" ? null : Number(e.target.value)) : e.target.value;
      if (f === "split") updateCrTotal();
    });
    crRows.addEventListener("click", (e) => {
      const x = e.target.closest("[data-x]");
      if (x) { credits.splice(+x.dataset.x, 1); drawCr(); }
    });
    crRows.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); } });
    $("#crAdd").addEventListener("click", () => {
      credits.push({ name: "", role: "", split: null });
      drawCr();
      crRows.querySelector(".cr-row:last-child [data-f=name]").focus();
    });
    $("#crCopy").addEventListener("click", async () => {
      const byRole = new Map();
      credits.filter((c) => c.name.trim()).forEach((c) => {
        const r = c.role.trim() || "Credit";
        byRole.set(r, [...(byRole.get(r) || []), c.name.trim()]);
      });
      if (!byRole.size) return toast("Add a credit with a name first", true);
      const text = [...byRole].map(([r, names]) => `${r}: ${names.join(", ")}`).join("\n");
      await copyText(text);
      toast("Credits copied");
    });
    const isrcInput = field("isrc"), isrcNote = $("#isrcNote");
    const checkIsrc = () => {
      const v = isrcInput.value.trim();
      if (!v) { isrcNote.innerHTML = `<span class="muted">12 characters, e.g. country + registrant + year + number.</span>`; return; }
      isrcNote.innerHTML = isrcOk(v) ? `<span class="ok-text">✓ Valid format</span>` : `<span class="warn-text">Doesn’t look like an ISRC (CC-XXX-YY-NNNNN)</span>`;
    };
    isrcInput.addEventListener("blur", () => { isrcInput.value = fmtIsrc(isrcInput.value); checkIsrc(); });
    isrcInput.addEventListener("input", checkIsrc);
    checkIsrc();
    drawCr();

    /* ---------------- time ---------------- */
    if (!isNew) {
      const clock = $("#ttClock"), toggleBtn = $("#ttToggle"), note = $("#ttNote");
      const list = $("#ttList");
      $("#ttDate").value = new Date().toLocaleDateString("sv-SE");

      const running = () => Studio.timer.running;
      const mine = () => running() && running().track_id === t.id;
      const paintTotals = () => {
        const live = mine() ? Studio.timer.elapsed() : 0;
        $("#ttTotal").textContent = fmtHours(t.time_seconds + live);
        badge("time", t.time_seconds + live >= 60 ? fmtHours(t.time_seconds + live) : "");
      };
      const paintClock = () => {
        const r = running();
        clock.textContent = mine() ? fmtHMS(Studio.timer.elapsed()) : "0:00:00";
        clock.classList.toggle("on", !!mine());
        if (mine()) { toggleBtn.innerHTML = `${STOP} Stop timer`; toggleBtn.classList.remove("primary"); toggleBtn.classList.add("danger"); note.textContent = "Timer running — it keeps going if you close this window."; }
        else {
          toggleBtn.innerHTML = r ? `${PLAY} Switch timer to this track` : `${PLAY} Start timer`;
          toggleBtn.classList.add("primary"); toggleBtn.classList.remove("danger");
          note.textContent = r ? `A timer is currently running on “${r.title}”. Starting here will stop it.` : "";
        }
        paintTotals();
      };
      const dayLabel = (iso) => new Date(iso).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
      const paintList = () => {
        const done = t.time_entries.filter((e) => e.ended_at);
        $("#ttCount").textContent = done.length ? `${done.length} session${done.length === 1 ? "" : "s"}` : "";
        list.innerHTML = done.length ? done.map((e) => `
          <div class="tt-row" data-id="${e.id}">
            <span class="tt-day">${esc(dayLabel(e.started_at))}</span>
            <span class="tt-text ellipsis ${e.note ? "" : "muted"}">${esc(e.note || (e.started_at === e.ended_at ? "Logged manually" : "Timer"))}</span>
            <span class="tt-dur mono">${esc(fmtHours(e.seconds))}</span>
            <button class="cl-x" type="button" data-del title="Delete entry" aria-label="Delete entry">${XICON}</button>
          </div>`).join("") : `<div class="cr-empty muted">No time logged yet.</div>`;
      };
      const reload = async () => {
        const fresh = await api("GET", `/api/tracks/${t.id}`);
        t.time_entries = fresh.time_entries; t.time_seconds = fresh.time_seconds;
        changed = true;
        paintList(); paintClock();
      };
      toggleBtn.addEventListener("click", async () => {
        if (mine()) { await Studio.timer.stop(); await reload(); toast("Timer stopped"); }
        else {
          const wasOther = !!running();
          await Studio.timer.start(t.id);
          if (wasOther) await reload();   // the previous timer was closed out
          changed = true;
          toast("Timer started");
        }
      });
      $("#ttAdd").addEventListener("click", async () => {
        const minutes = parseFloat($("#ttMin").value);
        if (!minutes || minutes <= 0) return toast("Enter the minutes worked", true);
        const fresh = await api("POST", `/api/tracks/${t.id}/time`, { minutes, note: $("#ttText").value, date: $("#ttDate").value });
        t.time_entries = fresh.time_entries; t.time_seconds = fresh.time_seconds; changed = true;
        $("#ttMin").value = ""; $("#ttText").value = "";
        paintList(); paintClock();
      });
      $(".tt-add").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); $("#ttAdd").click(); } });
      list.addEventListener("click", async (e) => {
        const row = e.target.closest(".tt-row");
        if (!row || !e.target.closest("[data-del]")) return;
        const res = await api("DELETE", `/api/time/${row.dataset.id}`);
        await reload();
        Studio.offerUndo(res, { onDone: reload });
      });
      offTimer = Studio.timer.on(paintClock);
      paintList(); paintClock();
    }

    updateBadges();
    showTab(startTab || "details");
    if (isNew) $("[name=title]").focus();
  }

  Studio.trackModal = trackModal;
})();
