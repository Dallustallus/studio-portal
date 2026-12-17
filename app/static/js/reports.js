/* Plug-in reports: failed, duplicates, usage, licences, import history. */
(() => {
  const { esc, api, toast } = Studio;
  const body = document.getElementById("repBody");
  const tabs = document.querySelectorAll("#repTabs .tab");
  const $ = (s, r = body) => r.querySelector(s);
  let current = "failed";

  function copyText(text) {
    if (navigator.clipboard?.writeText && window.isSecureContext) return navigator.clipboard.writeText(text);
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
    return Promise.resolve();
  }
  const link = (p) => `<a href="/plugins/?open=${p.id}"><b>${esc(p.name)}</b></a>`;
  const flags = (p) => `${p.enabled ? "" : `<span class="flag bad">Failed</span>`}${p.missing ? `<span class="flag dim">Missing</span>` : ""}`;
  const keepSeg = (p) => `<span class="seg mini" data-keep-for="${p.id}">${[["keep", "Keep"], ["retire", "Retire"]].map(([v, l]) => `<button type="button" data-keep="${v}" class="${p.keep_status === v ? "active " + v : ""}">${l}</button>`).join("")}</span>`;
  const stars = (n) => (n ? "★".repeat(n) + `<span class="muted">${"★".repeat(5 - n)}</span>` : `<span class="muted">—</span>`);
  const money = (c, v) => `${c}${Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  /* keep/retire buttons work the same everywhere */
  body.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-keep]"); if (!b) return;
    const seg = b.closest("[data-keep-for]"), id = +seg.dataset.keepFor;
    const was = b.classList.contains("active");
    const val = was ? "" : b.dataset.keep;
    await api("PUT", `/api/plugins/${id}`, { keep_status: val });
    seg.querySelectorAll("button").forEach((x) => x.className = x === b && val ? `active ${val}` : "");
  });

  const views = {
    async failed() {
      const r = await api("GET", "/api/reports/failed");
      const list = r.plugins;
      body.innerHTML = `
        <div class="rep-head"><div><b>${list.length}</b> plug-in${list.length === 1 ? "" : "s"} marked as not working.</div><span class="grow"></span>
          ${list.length ? `<button class="btn sm" id="copyFailed">Copy list</button><a class="btn sm" href="/api/reports/failed.csv">Export CSV</a>` : ""}</div>
        ${list.length ? `<table class="rtable"><thead><tr><th>Plug-in</th><th>Vendor</th><th>Since</th><th>What goes wrong</th><th></th></tr></thead><tbody>
          ${list.map((p) => `<tr data-id="${p.id}"><td>${link(p)}${p.version ? ` <span class="muted">${esc(p.version)}</span>` : ""}</td><td>${esc(p.vendor)}</td><td class="mono">${esc(p.failed_at) || "—"}</td>
            <td><input class="input slim" data-fnote value="${esc(p.fail_note)}" placeholder="Add a note…" maxlength="1000"></td>
            <td class="r"><button class="btn sm" data-fixed>Mark working</button></td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">Nothing is marked as failed. Mark a plug-in as failed from its detail panel (“Working in Cubase” switch).</div>`}
        ${r.blocklisted.length ? `<div class="rep-note"><b>Blocklisted by Cubase</b> <span class="muted">(from your import on ${esc(r.blocklist_from)})</span>
          <p class="muted" style="margin:.3rem 0 .5rem">Cubase refused to load these, usually because they crashed. They are not in the catalogue because Cubase leaves them out of the plug-in lists.</p>
          <ul class="plain-list">${r.blocklisted.map((b) => `<li><b>${esc(b.name)}</b> <span class="muted mono">${esc(b.path)}</span></li>`).join("")}</ul></div>` : ""}`;
      $("#copyFailed")?.addEventListener("click", async () => {
        await copyText(list.map((p) => `${p.name} (${p.vendor || "unknown vendor"})${p.fail_note ? " — " + p.fail_note : ""}`).join("\n"));
        toast("List copied");
      });
      body.querySelectorAll("[data-fnote]").forEach((i) => i.addEventListener("change", () => api("PUT", `/api/plugins/${i.closest("tr").dataset.id}`, { fail_note: i.value })));
      body.querySelectorAll("[data-fixed]").forEach((b) => b.addEventListener("click", async () => {
        await api("PUT", `/api/plugins/${b.closest("tr").dataset.id}`, { enabled: true });
        toast("Marked as working"); views.failed();
      }));
    },

    async duplicates() {
      const mode = sessionStorage.getItem("rep.dupMode") || "job";
      body.innerHTML = `<div class="rep-head"><div class="seg" id="dupMode"><button data-m="job" class="${mode === "job" ? "active" : ""}">Same job</button><button data-m="look" class="${mode === "look" ? "active" : ""}">Look-alikes</button></div>
        <span class="grow"></span><a class="btn sm" href="/plugins/?review=retire">See everything marked Retire</a></div><div id="dupBody"></div>`;
      $("#dupMode").addEventListener("click", (e) => { const b = e.target.closest("[data-m]"); if (b) { sessionStorage.setItem("rep.dupMode", b.dataset.m); views.duplicates(); } });
      const out = $("#dupBody");
      const row = (p) => `<tr><td>${link(p)} ${flags(p)}</td><td>${esc(p.vendor)}</td><td class="mono">${esc(p.version) || "—"}</td><td class="stars-cell">${stars(p.rating)}</td>
        <td>${p.use_count ? `${p.use_count} track${p.use_count > 1 ? "s" : ""}${p.last_used ? ` <span class="muted">· ${esc(p.last_used)}</span>` : ""}` : `<span class="muted">never</span>`}</td><td class="r">${keepSeg(p)}</td></tr>`;
      const head = `<thead><tr><th>Plug-in</th><th>Vendor</th><th>Version</th><th>Rating</th><th>Used</th><th class="r">Decision</th></tr></thead>`;
      if (mode === "job") {
        const tagSel = sessionStorage.getItem("rep.dupTag");
        const first = await api("GET", "/api/reports/duplicates");
        const tag = tagSel && first.tags.some((t) => t.tag === tagSel) ? tagSel : first.tags[0]?.tag;
        const r = await api("GET", `/api/reports/duplicates?tag=${encodeURIComponent(tag || "")}`);
        out.innerHTML = `<p class="muted" style="margin:.2rem 0 .8rem">Pick a job, and compare every plug-in that does it. The most-used come first, so the ones at the bottom are the easy decisions.</p>
          <label class="inline-sel" style="margin-bottom:.8rem">Job <select class="input" id="dupTag">${first.tags.map((t) => `<option value="${esc(t.tag)}" ${t.tag === tag ? "selected" : ""}>${esc(t.tag)} (${t.n})</option>`).join("")}</select></label>
          <table class="rtable">${head}<tbody>${r.plugins.map(row).join("")}</tbody></table>`;
        $("#dupTag").addEventListener("change", (e) => { sessionStorage.setItem("rep.dupTag", e.target.value); views.duplicates(); });
      } else {
        const groups = await api("GET", "/api/reports/lookalikes");
        out.innerHTML = `<p class="muted" style="margin:.2rem 0 .8rem">Plug-ins whose names are the same or nearly the same: re-installs, old versions, mono/stereo variants. ${groups.length} group${groups.length === 1 ? "" : "s"} found.</p>
          ${groups.map((g) => `<div class="dup-group"><span class="tagchip kind">${esc(g.label)}</span><table class="rtable">${head}<tbody>${g.plugins.map(row).join("")}</tbody></table></div>`).join("") || `<div class="empty">No look-alikes found.</div>`}`;
      }
    },

    async usage() {
      const r = await api("GET", "/api/reports/usage");
      const max = Math.max(1, ...r.most_used.map((p) => p.use_count));
      body.innerHTML = `
        <div class="rep-tiles"><div class="tile"><div class="n">${r.used_total}</div><div class="l">used on a track</div></div>
          <div class="tile"><div class="n">${r.never.length}</div><div class="l">never used</div></div>
          <div class="tile"><div class="n">${r.total}</div><div class="l">in catalogue</div></div></div>
        ${r.used_total ? "" : `<div class="rep-note">Nothing is logged yet. Open a track and use its <b>Plug-ins</b> tab, or the “Used on tracks” section of a plug-in, to start building this report.</div>`}
        <div class="two-col rep-cols">
          <div class="card"><h2>Most used</h2>${r.most_used.length ? `<ul class="bars">${r.most_used.map((p) => `<li><div class="b-name">${link(p)} <span class="muted">${esc(p.vendor)}</span></div><div class="b-bar"><i style="width:${100 * p.use_count / max}%"></i></div><span class="mono">${p.use_count}</span></li>`).join("")}</ul>` : `<div class="empty">No usage yet.</div>`}</div>
          <div class="card"><h2>Never used</h2><input class="input slim" id="neverQ" placeholder="Filter…" style="margin:.2rem 0 .6rem"><div id="neverList"></div></div>
        </div>`;
      const nl = $("#neverList");
      const draw = () => {
        const q = $("#neverQ").value.toLowerCase();
        const l = r.never.filter((p) => !q || (p.name + " " + p.vendor + " " + p.tags.join(" ")).toLowerCase().includes(q));
        nl.innerHTML = `<ul class="plain-list tight">${l.slice(0, 200).map((p) => `<li><div class="grow">${link(p)} ${flags(p)}<div class="muted" style="font-size:.78rem">${esc(p.vendor)}${p.tags.length ? " · " + esc(p.tags.slice(0, 3).join(", ")) : ""}</div></div>${keepSeg(p)}</li>`).join("")}</ul>${l.length > 200 ? `<p class="muted">Showing 200 of ${l.length}. Filter to narrow it down.</p>` : ""}`;
      };
      $("#neverQ").addEventListener("input", draw); draw();
    },

    async licences() {
      const r = await api("GET", "/api/reports/licences");
      body.innerHTML = `
        <div class="rep-tiles"><div class="tile"><div class="n">${r.total}</div><div class="l">with licence details</div></div>
          ${r.totals.map((t) => `<div class="tile"><div class="n">${money(t.currency, t.total)}</div><div class="l">spent (${t.count} priced)</div></div>`).join("")}
          <div class="tile ${r.due ? "warn" : ""}"><div class="n">${r.due}</div><div class="l">renewals due in 60 days</div></div></div>
        <div class="rep-head"><span class="muted">Add details in a plug-in's panel under “Licence &amp; purchase”. Serial numbers are never shown here or exported.</span><span class="grow"></span>
          ${r.total ? `<a class="btn sm" href="/api/reports/licences.csv">Export CSV</a>` : ""}</div>
        ${r.total ? `<table class="rtable"><thead><tr><th>Plug-in</th><th>Vendor</th><th>Licence</th><th>Bought from</th><th class="r">Price</th><th>Purchased</th><th>Renewal / update</th></tr></thead><tbody>
          ${r.plugins.map((p) => `<tr><td>${link(p)}</td><td>${esc(p.vendor)}</td><td>${esc(p.licence_type) || "—"}</td><td>${esc(p.licence_source) || "—"}</td>
            <td class="r mono">${p.licence_price == null ? "—" : money(p.licence_currency, p.licence_price)}</td><td class="mono">${esc(p.licence_date) || "—"}</td>
            <td class="mono ${p.renewal_state}">${esc(p.licence_renewal) || "—"}${p.renewal_state === "overdue" ? " · overdue" : p.renewal_state === "soon" ? " · soon" : ""}</td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">No licence details yet.</div>`}`;
    },

    async imports() {
      const log = await api("GET", "/api/import-log");
      const list = (title, items, fmt) => items?.length ? `<div class="log-sec"><b>${title} (${items.length})</b><ul class="plain-list tight">${items.map(fmt).join("")}</ul></div>` : "";
      body.innerHTML = log.length ? `<p class="muted" style="margin:.2rem 0 .8rem">Every time you import a Cubase report, what changed is recorded here. Plug-ins that disappear are flagged “Missing”, never deleted.</p>
        <div class="log-list">${log.map((l) => `<details class="log-item"><summary><span class="mono">${esc(l.created_at.slice(0, 16))}</span><span class="grow ellipsis">${esc(l.filename) || "Cubase report"}</span>
          <span class="tagchip">${l.found} found</span>${l.added ? `<span class="tagchip ok">+${l.added} new</span>` : ""}${l.changed ? `<span class="tagchip kind">${l.changed} changed</span>` : ""}${l.missing ? `<span class="tagchip bad">${l.missing} missing</span>` : ""}</summary>
          <div class="log-body">${list("New", l.details.new, (p) => `<li>${esc(p.name)} <span class="muted">${esc(p.vendor)}</span></li>`)}
            ${list("Changed", l.details.changed, (p) => `<li>${esc(p.name)} <span class="muted">${esc(p.changes.join("; "))}</span></li>`)}
            ${list("Went missing", l.details.missing, (p) => `<li>${esc(p.name)} <span class="muted">${esc(p.vendor)}</span></li>`)}
            ${list("Came back", l.details.restored, (p) => `<li>${esc(p.name)} <span class="muted">${esc(p.vendor)}</span></li>`)}
            ${list("Blocklisted by Cubase", l.details.blocklisted, (p) => `<li>${esc(p.name)}</li>`)}
            ${!l.added && !l.changed && !l.missing ? `<span class="muted">No changes.</span>` : ""}</div></details>`).join("")}</div>`
        : `<div class="empty">No imports recorded yet. Import a report from Settings → Plug-in catalogue.</div>`;
    },
  };

  function show(name) {
    current = views[name] ? name : "failed";
    tabs.forEach((t) => t.classList.toggle("active", t.dataset.tab === current));
    history.replaceState(null, "", "#" + current);
    body.innerHTML = `<div class="empty">Loading…</div>`;
    views[current]().catch(() => {});
  }
  tabs.forEach((t) => t.addEventListener("click", () => show(t.dataset.tab)));
  show(location.hash.slice(1));
})();
