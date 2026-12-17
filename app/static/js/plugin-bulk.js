/* Bulk image import: pick lots of screenshots, match them to plug-ins by file name,
   check the matches, then upload. Nothing is saved until you press Import. */
(() => {
  const { esc, api, toast, openModal } = Studio;
  const btn = document.getElementById("bulkImages");
  if (!btn) return;
  const IMG = /\.(png|jpe?g|webp|gif)$/i;
  const label = (n) => `${n.name} — ${n.vendor || "Unknown vendor"}`;
  const HIGH = 0.9, MAYBE = 0.7;

  btn.addEventListener("click", async () => {
    const names = await api("GET", "/api/plugins/names");
    const byLabel = new Map(names.map((n) => [label(n), n]));
    const byId = new Map(names.map((n) => [n.id, n]));
    let items = [];
    const urls = [];

    const m = openModal({
      title: "Import images", width: 980, saveLabel: "Import",
      onClose: () => urls.forEach((u) => URL.revokeObjectURL(u)),
      html: `<div class="bulk">
        <div class="bulk-drop" id="bDrop">
          <b>Drop screenshots here</b>, or <button type="button" class="linkish" id="bFiles">choose files</button> · <button type="button" class="linkish" id="bFolder">choose a folder</button>
          <div class="muted">Name each file after its plug-in, e.g. “FabFilter Pro-Q 3.png”. They are matched up for you to check; nothing is saved until you press Import.</div>
        </div>
        <div id="bReview" hidden>
          <div class="bulk-summary"><span id="bSummary"></span><span class="grow"></span>
            <label class="check-row"><input type="checkbox" id="bOnlyCheck"> Only show ones to check</label>
            <button type="button" class="btn sm" id="bMore">Add more…</button></div>
          <div class="bulk-table" id="bTable"></div>
          <div class="bulk-prog" id="bProg" hidden><div class="bar"><i></i></div><span></span></div>
        </div>
        <input type="file" id="bFileIn" accept="image/*" multiple hidden>
        <input type="file" id="bDirIn" webkitdirectory hidden>
        <datalist id="bNames">${names.map((n) => `<option value="${esc(label(n))}">`).join("")}</datalist>
      </div>`,
      onSave: async () => {
        const jobs = new Map();
        for (const it of items) if (it.include && it.pick) (jobs.get(it.pick.id) || jobs.set(it.pick.id, []).get(it.pick.id)).push(it);
        const total = [...jobs.values()].reduce((a, b) => a + b.length, 0);
        if (!total) return false;
        const prog = q("#bProg"), bar = prog.querySelector("i"), txt = prog.querySelector("span");
        prog.hidden = false;
        let done = 0, failed = 0;
        for (const [pid, list] of jobs) {
          list.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
          try {
            const withFile = list.filter((it) => it.file);
            const withPath = list.filter((it) => it.path && !it.file);
            if (withFile.length) {
              const fd = new FormData();
              withFile.forEach((it) => fd.append("files", it.file, it.file.name));
              await api("POST", `/api/plugins/${pid}/images`, fd);
            }
            if (withPath.length) {
              await api("POST", `/api/plugins/${pid}/images/from-paths`, { paths: withPath.map((it) => it.path) });
            }
          } catch (_) { failed += list.length; }
          done += list.length;
          bar.style.width = (100 * done / total) + "%";
          txt.textContent = `Uploaded ${done} of ${total}…`;
        }
        toast(failed ? `Imported ${total - failed} images, ${failed} failed` : `Imported ${total} image${total === 1 ? "" : "s"} for ${jobs.size} plug-in${jobs.size === 1 ? "" : "s"}`, !!failed);
        window.Catalogue?.reload();
      },
    });
    const q = (s) => m.el.querySelector(s);
    const saveBtn = q("[data-save]");
    saveBtn.disabled = true;

    /* ---- adding files ---- */
    async function addMatched(entries) {
      // entries: [{ name, file? | path?, url }]
      if (!entries.length) return toast("Those aren't images", true);
      if (items.length + entries.length > 600) {
        entries = entries.slice(0, 600 - items.length);
        toast("Only the first 600 images are handled at once", true);
      }
      const res = await api("POST", "/api/plugins/match-images", { files: entries.map((e) => e.name) });
      entries.forEach((entry, i) => {
        const top = res[i].candidates[0], next = res[i].candidates[1];
        if (entry.url && entry.url.startsWith("blob:")) urls.push(entry.url);
        const confident = top && top.score >= HIGH && (!next || top.score - next.score >= 0.05);
        items.push({
          file: entry.file || null, path: entry.path || null, url: entry.url,
          name: entry.name, cands: res[i].candidates,
          pick: top && top.score >= 0.6 ? byId.get(top.id) : null, score: top ? top.score : 0,
          include: !!confident,
        });
      });
      q("#bDrop").hidden = true; q("#bReview").hidden = false;
      drawTable();
    }
    async function addFiles(files) {
      files = [...files].filter((f) => IMG.test(f.name) || f.type.startsWith("image/"));
      if (!files.length) return toast("Those aren't images", true);
      const entries = files.map((file) => {
        const url = URL.createObjectURL(file);
        return { file, name: file.webkitRelativePath || file.name, url };
      });
      await addMatched(entries);
    }
    async function addFolderPath(folder) {
      const scanned = await api("POST", "/api/plugins/scan-image-folder", { folder });
      const list = scanned.files || [];
      if (!list.length) return toast("No images in that folder", true);
      await addMatched(list.map((f) => ({
        path: f.path, name: f.name,
        url: `/api/local-media?path=${encodeURIComponent(f.path)}`,
      })));
    }
    const confText = (it) => {
      const st = state(it);
      const conf = it.pick && it.cands.find((c) => c.id === it.pick.id);
      if (st === "ok") return "Matched";
      if (st === "none") return "No match";
      return !conf ? "Check" : conf.score >= HIGH ? "Several match" : `Check · ${Math.round(conf.score * 100)}%`;
    };
    const state = (it) => (!it.pick ? "none" : it.include ? "ok" : "check");

    function rowHtml(it, i) {
      const st = state(it);
      return `<div class="bulk-row ${st}" data-i="${i}">
        <input type="checkbox" data-inc ${it.include ? "checked" : ""} ${it.pick ? "" : "disabled"} title="Import this image">
        <img src="${it.url}" alt="">
        <div class="bf ellipsis" title="${esc(it.name)}">${esc(it.name)}</div>
        <input class="input" list="bNames" data-pick placeholder="Type a plug-in name…" value="${it.pick ? esc(label(it.pick)) : ""}">
        <span class="conf ${st}" data-conf>${confText(it)}</span>
      </div>`;
    }
    function summary() {
      const c = { ok: 0, check: 0, none: 0 };
      items.forEach((it) => c[state(it)]++);
      const ready = items.filter((it) => it.include && it.pick).length;
      q("#bSummary").textContent = `${items.length} image${items.length === 1 ? "" : "s"}: ${c.ok} ready · ${c.check} to check · ${c.none} unmatched`;
      saveBtn.textContent = `Import ${ready} image${ready === 1 ? "" : "s"}`;
      saveBtn.disabled = !ready;
    }
    function drawTable() {
      const only = q("#bOnlyCheck").checked;
      q("#bTable").innerHTML = items.map((it, i) => (only && state(it) === "ok" ? "" : rowHtml(it, i))).join("") || `<div class="empty">Everything matched. Press Import.</div>`;
      summary();
    }
    function refreshRow(row, it) {
      const st = state(it);
      row.className = `bulk-row ${st}`;
      const c = row.querySelector("[data-conf]");
      c.className = `conf ${st}`;
      c.textContent = confText(it);
      const cb = row.querySelector("[data-inc]");
      cb.checked = it.include; cb.disabled = !it.pick;
      summary();
    }

    const table = q("#bTable");
    table.addEventListener("change", (e) => {
      const row = e.target.closest(".bulk-row"); if (!row) return;
      const it = items[+row.dataset.i];
      if (e.target.matches("[data-inc]")) it.include = e.target.checked;
      if (e.target.matches("[data-pick]")) {
        const n = byLabel.get(e.target.value.trim());
        it.pick = n || null;
        it.include = !!n;                 // choosing by hand = you've checked it
      }
      refreshRow(row, it);
    });
    table.addEventListener("click", (e) => {
      if (e.target.matches("img")) {      // click thumbnail → quick look
        const row = e.target.closest(".bulk-row");
        openModal({ title: items[+row.dataset.i].name, width: 760, html: `<img src="${e.target.src}" style="max-width:100%;display:block;margin:0 auto" alt="">` });
      }
    });
    q("#bOnlyCheck").addEventListener("change", drawTable);

    /* ---- pickers + drop ---- */
    const fileIn = q("#bFileIn"), dirIn = q("#bDirIn"), drop = q("#bDrop");
    q("#bFiles").addEventListener("click", () => fileIn.click());
    q("#bFolder").addEventListener("click", () => {
      const d = Studio.desktopApi();
      if (!d) { dirIn.click(); return; }
      d.choose_folder().then((p) => { if (p) addFolderPath(p); });
    });
    q("#bMore").addEventListener("click", () => fileIn.click());
    fileIn.addEventListener("change", () => { addFiles(fileIn.files); fileIn.value = ""; });
    dirIn.addEventListener("change", () => { addFiles(dirIn.files); dirIn.value = ""; });
    const dropTarget = q(".bulk");
    dropTarget.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
    dropTarget.addEventListener("dragleave", (e) => { if (e.target === dropTarget || e.target === drop) drop.classList.remove("over"); });
    dropTarget.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); addFiles(e.dataTransfer.files); });
  });
})();
