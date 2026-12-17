/* Plug-in collections: list page + ordered detail page. */
(() => {
  const { esc, api, toast, openModal } = Studio;
  const page = document.getElementById("collPage");
  const activeId = +page.dataset.active || 0;
  const body = document.getElementById("collBody"), actions = document.getElementById("collActions");
  const title = document.getElementById("collTitle"), sub = document.getElementById("collSub");
  const $ = (s, r = document) => r.querySelector(s);

  function copyText(text) {
    if (navigator.clipboard?.writeText && window.isSecureContext) return navigator.clipboard.writeText(text);
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
    return Promise.resolve();
  }
  const hue = (s) => { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
  const thumb = (p) => p.cover
    ? `style="background-image:url('${esc(p.cover)}')"`
    : `style="background:linear-gradient(135deg,hsl(${hue(p.vendor || p.name)} 38% 30%),hsl(${(hue(p.vendor || p.name) + 45) % 360} 42% 16%))"`;

  function collectionModal(c, done) {
    openModal({
      title: c ? "Edit collection" : "New collection", width: 460, saveLabel: c ? "Save" : "Create",
      html: `<label class="field"><span class="lbl">Name</span><input class="input" name="name" value="${esc(c?.name || "")}" placeholder="e.g. Vocal chain"></label>
        <label class="field"><span class="lbl">Description</span><textarea class="input" name="description" rows="3" placeholder="What is this set for?">${esc(c?.description || "")}</textarea></label>`,
      onDelete: c ? async () => { Studio.offerUndo(await api("DELETE", `/api/collections/${c.id}`), { persist: true }); location.href = "/plugins/collections"; } : null,
      deleteLabel: "Delete collection", confirmDelete: "Delete this collection? The plug-ins themselves are not touched.",
      onSave: async (m) => {
        const name = m.querySelector("[name=name]").value.trim(), description = m.querySelector("[name=description]").value;
        if (!name) { toast("Give it a name", true); return false; }
        const saved = c ? await api("PUT", `/api/collections/${c.id}`, { name, description }) : await api("POST", "/api/collections", { name, description });
        done(saved);
      },
    });
  }

  /* ---------------- list ---------------- */
  async function showList() {
    actions.innerHTML = `<button class="btn primary" id="newColl">+ New collection</button>`;
    $("#newColl").addEventListener("click", () => collectionModal(null, (c) => (location.href = `/plugins/collections/${c.id}`)));
    const list = await api("GET", "/api/collections");
    if (!list.length) { body.innerHTML = `<div class="empty">No collections yet. Create one, then add plug-ins here or from a plug-in's detail panel.</div>`; return; }
    body.innerHTML = `<div class="coll-grid">${list.map((c) => `<a class="coll-card" href="/plugins/collections/${c.id}">
      <div class="coll-name">${esc(c.name)}</div>
      <div class="muted coll-desc">${esc(c.description) || "&nbsp;"}</div>
      <div class="coll-n">${c.n} plug-in${c.n === 1 ? "" : "s"}</div></a>`).join("")}</div>`;
  }

  /* ---------------- detail ---------------- */
  async function showDetail() {
    let c = await api("GET", `/api/collections/${activeId}`);
    const names = await api("GET", "/api/plugins/names");
    const byLabel = new Map(names.map((n) => [`${n.name} — ${n.vendor || "Unknown vendor"}`, n]));

    function head() {
      title.textContent = c.name;
      sub.textContent = c.description || `${c.items.length} plug-in${c.items.length === 1 ? "" : "s"}, in the order you set.`;
      actions.innerHTML = `<a class="btn ghost" href="/plugins/collections">‹ All collections</a>
        <button class="btn" id="copyList">Copy list</button><a class="btn" href="/plugins/print?collection=${c.id}&group=none&details=1" target="_blank" rel="noopener">Print</a><button class="btn" id="editColl">Edit</button>`;
      $("#editColl").addEventListener("click", () => collectionModal(c, (saved) => { c.name = saved.name; c.description = saved.description; head(); }));
      $("#copyList").addEventListener("click", async () => {
        await copyText(`${c.name}\n` + c.items.map((it, i) => `${i + 1}. ${it.plugin.name} (${it.plugin.vendor || "unknown vendor"})${it.note ? " — " + it.note : ""}`).join("\n"));
        toast("List copied");
      });
    }

    function draw() {
      body.innerHTML = `
        <div class="coll-add"><input class="input" id="addPick" list="addNames" placeholder="Add a plug-in — start typing its name…" autocomplete="off">
          <datalist id="addNames">${names.filter((n) => !c.items.some((i) => i.plugin.id === n.id)).map((n) => `<option value="${esc(`${n.name} — ${n.vendor || "Unknown vendor"}`)}">`).join("")}</datalist></div>
        ${c.items.length ? `<ol class="coll-list" id="collList">${c.items.map((it) => {
          const p = it.plugin;
          return `<li data-id="${p.id}">
            <span class="grip" title="Drag to reorder">⋮⋮</span>
            <div class="coll-thumb" ${thumb(p)}></div>
            <div class="coll-main"><a class="coll-pname" href="/plugins/?open=${p.id}">${esc(p.name)}</a>
              <span class="muted"> · ${esc(p.vendor || "Unknown vendor")}</span>
              ${p.enabled ? "" : `<span class="flag bad">Failed</span>`}${p.missing ? `<span class="flag dim">Missing</span>` : ""}
              <input class="input slim" data-note value="${esc(it.note)}" placeholder="Note — e.g. first in the chain, gentle settings" maxlength="500"></div>
            <span class="tagchip kind">${p.kind === "Effect" ? "FX" : esc(p.kind)}</span>
            <button class="icon-btn" data-rm title="Remove from collection">✕</button></li>`;
        }).join("")}</ol>` : `<div class="empty">Empty. Add plug-ins above, or use “Collections” in any plug-in's detail panel.</div>`}`;
      const add = $("#addPick");
      add.addEventListener("change", async () => {
        const n = byLabel.get(add.value.trim()); if (!n) return;
        await api("POST", `/api/collections/${c.id}/plugins`, { plugin_id: n.id });
        c = await api("GET", `/api/collections/${c.id}`); head(); draw();
      });
      const list = $("#collList");
      if (!list) return;
      list.addEventListener("change", (e) => {
        if (e.target.matches("[data-note]")) api("PUT", `/api/collections/${c.id}/plugins/${e.target.closest("li").dataset.id}`, { note: e.target.value });
      });
      list.addEventListener("click", async (e) => {
        const rm = e.target.closest("[data-rm]"); if (!rm) return;
        await api("DELETE", `/api/collections/${c.id}/plugins/${rm.closest("li").dataset.id}`);
        c = await api("GET", `/api/collections/${c.id}`); head(); draw();
      });
      Sortable.create(list, {
        handle: ".grip", animation: 140,
        onEnd: () => api("POST", `/api/collections/${c.id}/reorder`, { ids: [...list.children].map((li) => +li.dataset.id) }),
      });
    }
    head(); draw();
  }

  (activeId ? showDetail() : showList()).catch(() => {});
})();
