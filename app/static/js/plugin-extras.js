/* Drawer sections that save immediately (not part of the Save button):
   collections, "used on tracks" and favourite presets. */
window.PluginExtras = (() => {
  const { esc, api, toast, openModal, askConfirm } = Studio;
  let trackCache = null;
  const tracks = async () => (trackCache ||= await api("GET", "/api/tracks-lite"));

  function mount(el, plugin, opt) {
    const pid = plugin.id;
    let colls = opt.collections || [];
    let memberOf = [...(plugin.collections || [])];
    let usage = [], presets = [];
    const alive = () => el.isConnected && plugin.id === pid;

    el.innerHTML = `
      <details class="dr-sec" data-sec="colls"><summary>Collections <span class="sec-count"></span></summary><div class="dr-sec-body"></div></details>
      <details class="dr-sec" data-sec="usage"><summary>Used on tracks <span class="sec-count"></span></summary><div class="dr-sec-body"></div></details>
      <details class="dr-sec" data-sec="presets"><summary>Presets &amp; settings <span class="sec-count"></span></summary><div class="dr-sec-body"></div></details>`;
    const sec = (k) => el.querySelector(`[data-sec=${k}]`);
    const body = (k) => sec(k).querySelector(".dr-sec-body");
    const count = (k, n) => (sec(k).querySelector(".sec-count").textContent = n ? n : "");

    /* ---------- collections ---------- */
    function drawColls() {
      count("colls", memberOf.length);
      const mine = colls.filter((c) => memberOf.includes(c.id));
      const others = colls.filter((c) => !memberOf.includes(c.id));
      body("colls").innerHTML = `
        <div class="chips-row">${mine.map((c) => `<span class="tagchip coll"><a href="/plugins/collections/${c.id}">${esc(c.name)}</a><button type="button" data-leave="${c.id}" title="Remove from collection">✕</button></span>`).join("") || '<span class="muted">Not in any collection.</span>'}</div>
        <div class="add-row">
          ${others.length ? `<select class="input" id="collPick"><option value="">Add to collection…</option>${others.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select>` : ""}
          <button type="button" class="btn sm" id="collNew">New collection…</button>
        </div>`;
      body("colls").querySelectorAll("[data-leave]").forEach((b) => b.addEventListener("click", async () => {
        await api("DELETE", `/api/collections/${b.dataset.leave}/plugins/${pid}`);
        memberOf = memberOf.filter((x) => x !== +b.dataset.leave); changed(); drawColls();
      }));
      body("colls").querySelector("#collPick")?.addEventListener("change", async (e) => {
        if (!e.target.value) return;
        await api("POST", `/api/collections/${e.target.value}/plugins`, { plugin_id: pid });
        memberOf.push(+e.target.value); changed(); drawColls(); toast("Added to collection");
      });
      body("colls").querySelector("#collNew").addEventListener("click", () => openModal({
        title: "New collection", saveLabel: "Create & add",
        html: `<label class="field"><span class="lbl">Name</span><input class="input" name="name" placeholder="e.g. Vocal chain" autofocus></label>`,
        onSave: async (m) => {
          const name = m.querySelector("[name=name]").value.trim();
          if (!name) { toast("Give it a name", true); return false; }
          const c = await api("POST", "/api/collections", { name });
          await api("POST", `/api/collections/${c.id}/plugins`, { plugin_id: pid });
          colls = [...colls, { id: c.id, name: c.name, description: "", n: 1 }]; opt.onCollections?.(colls);
          memberOf.push(c.id); changed(); if (alive()) drawColls();
          toast("Collection created");
        },
      }));
    }
    const changed = () => opt.onChange({ collections: [...memberOf], use_count: usage.length, presets: presets.map((p) => p.name) });

    /* ---------- usage ---------- */
    function drawUsage() {
      count("usage", usage.length);
      body("usage").innerHTML = `
        ${usage.length ? `<ul class="plain-list">${usage.map((u) => `<li data-u="${u.id}">
          <div class="grow"><a href="/projects/${u.project_id || ""}?track=${u.track_id}"><b>${esc(u.track)}</b></a>${u.project ? ` <span class="muted">· ${esc(u.project)}</span>` : ""}
            <input class="input slim" data-note value="${esc(u.note)}" placeholder="How did you use it? (optional)" maxlength="300"></div>
          <button type="button" class="icon-btn" data-rm title="Remove">✕</button></li>`).join("")}</ul>` : '<p class="muted" style="margin:.2rem 0 .6rem">Not logged on any track yet.</p>'}
        <div class="add-row"><select class="input" id="trackPick"><option value="">Loading tracks…</option></select><button type="button" class="btn sm" id="useAdd" disabled>Log use</button></div>`;
      body("usage").querySelectorAll("li").forEach((li) => {
        li.querySelector("[data-rm]").addEventListener("click", async () => {
          await api("DELETE", `/api/usage/${li.dataset.u}`);
          usage = usage.filter((u) => u.id !== +li.dataset.u); changed(); drawUsage();
        });
        li.querySelector("[data-note]").addEventListener("change", (e) => api("PUT", `/api/usage/${li.dataset.u}`, { note: e.target.value }));
      });
      tracks().then((list) => {
        if (!alive()) return;
        const sel = body("usage").querySelector("#trackPick");
        if (!sel) return;
        const used = new Set(usage.map((u) => u.track_id));
        const groups = new Map();
        for (const t of list) if (!used.has(t.id)) (groups.get(t.project || "No project") || groups.set(t.project || "No project", []).get(t.project || "No project")).push(t);
        sel.innerHTML = `<option value="">Log use on a track…</option>` + [...groups].map(([g, ts]) => `<optgroup label="${esc(g)}">${ts.map((t) => `<option value="${t.id}">${esc(t.title)}</option>`).join("")}</optgroup>`).join("");
        const add = body("usage").querySelector("#useAdd");
        sel.addEventListener("change", () => (add.disabled = !sel.value));
        add.addEventListener("click", async () => {
          await api("POST", "/api/usage", { plugin_id: pid, track_id: +sel.value });
          usage = await api("GET", `/api/plugins/${pid}/usage`); changed(); drawUsage(); toast("Logged");
        });
      });
    }

    /* ---------- presets ---------- */
    function presetModal(pr) {
      openModal({
        title: pr ? "Edit preset" : "New preset", saveLabel: pr ? "Save" : "Add", width: 480,
        html: `<label class="field"><span class="lbl">Name</span><input class="input" name="name" value="${esc(pr?.name || "")}" placeholder="e.g. Vocal air"></label>
          <label class="field"><span class="lbl">Settings / notes</span><textarea class="input" name="details" rows="5" placeholder="What the settings are, when to use it…">${esc(pr?.details || "")}</textarea></label>`,
        onDelete: pr ? async () => { const res = await api("DELETE", `/api/presets/${pr.id}`); presets = presets.filter((x) => x.id !== pr.id); changed(); if (alive()) drawPresets(); Studio.offerUndo(res, { onDone: () => { if (window.Catalogue) Catalogue.open(pid); } }); } : null,
        deleteLabel: "Delete preset", confirmDelete: "Delete this preset?",
        onSave: async (m) => {
          const name = m.querySelector("[name=name]").value.trim(), details = m.querySelector("[name=details]").value;
          if (!name) { toast("Give the preset a name", true); return false; }
          if (pr) { const r = await api("PUT", `/api/presets/${pr.id}`, { name, details }); Object.assign(pr, r); }
          else presets.push(await api("POST", `/api/plugins/${pid}/presets`, { name, details }));
          presets.sort((a, b) => a.name.localeCompare(b.name)); changed(); if (alive()) drawPresets();
        },
      });
    }
    function drawPresets() {
      count("presets", presets.length);
      body("presets").innerHTML = `
        ${presets.length ? `<ul class="plain-list">${presets.map((p) => `<li data-p="${p.id}"><div class="grow"><b>${esc(p.name)}</b>${p.details ? `<div class="preset-text">${esc(p.details)}</div>` : ""}</div>
          <button type="button" class="icon-btn" data-edit title="Edit">✎</button></li>`).join("")}</ul>` : '<p class="muted" style="margin:.2rem 0 .6rem">No presets saved. Note down settings you like, like “vocal air boost”.</p>'}
        <div class="add-row"><button type="button" class="btn sm" id="presetAdd">Add preset</button></div>`;
      body("presets").querySelector("#presetAdd").addEventListener("click", () => presetModal(null));
      body("presets").querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => presetModal(presets.find((p) => p.id === +b.closest("li").dataset.p))));
    }

    drawColls(); drawUsage(); drawPresets();
    Promise.all([api("GET", `/api/plugins/${pid}/usage`), api("GET", `/api/plugins/${pid}/presets`)]).then(([u, p]) => {
      if (!alive()) return;
      usage = u; presets = p; drawUsage(); drawPresets();
    }).catch(() => {});
  }
  return { mount };
})();
