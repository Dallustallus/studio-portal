/* Shared helpers: fetch wrapper, toasts, modal, sidebar behaviour, project modal. */
window.Studio = (() => {
  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /* Lightweight Markdown → HTML for assistant answers (escape first; no raw HTML). */
  function formatMd(text) {
    const lines = String(text ?? "").replace(/\r\n/g, "\n").split("\n");
    const html = [];
    let inUl = false, inOl = false;
    const closeLists = () => {
      if (inUl) { html.push("</ul>"); inUl = false; }
      if (inOl) { html.push("</ol>"); inOl = false; }
    };
    const inline = (s) => esc(s)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*(?!\*)([^*]+)\*(?!\*)/g, "$1<em>$2</em>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\[(\d+)\]/g, "<span class=\"cite-ref\">[$1]</span>");
    const isSep = (t) => /^\|?[\s:|-]+\|[\s|:-]*\|?$/.test(t) && /-{3,}/.test(t);
    const isRow = (t) => t.includes("|") && !/^[-*]\s+/.test(t);
    const cells = (t) => {
      let s = t.trim();
      if (s.startsWith("|")) s = s.slice(1);
      if (s.endsWith("|")) s = s.slice(0, -1);
      return s.split("|").map((c) => c.trim());
    };
    for (let i = 0; i < lines.length; i++) {
      const t = lines[i].trimEnd().trim();
      if (!t) { closeLists(); continue; }
      if (/^(-{3,}|\*{3,}|_{3,})$/.test(t)) {
        closeLists();
        html.push("<hr class=\"md-hr\">");
        continue;
      }
      const next = (lines[i + 1] || "").trim();
      if (isRow(t) && isSep(next)) {
        closeLists();
        const head = cells(t);
        html.push("<table class=\"md-table\"><thead><tr>");
        head.forEach((c) => html.push(`<th>${inline(c)}</th>`));
        html.push("</tr></thead><tbody>");
        i += 2;
        while (i < lines.length) {
          const row = lines[i].trim();
          if (!row || !isRow(row) || isSep(row)) { i -= 1; break; }
          html.push("<tr>");
          cells(row).forEach((c) => html.push(`<td>${inline(c)}</td>`));
          html.push("</tr>");
          i += 1;
        }
        html.push("</tbody></table>");
        continue;
      }
      const h = t.match(/^(#{1,3})\s+(.+)$/);
      if (h) {
        closeLists();
        html.push(`<h4 class="md-h">${inline(h[2])}</h4>`);
        continue;
      }
      const ul = t.match(/^[-*]\s+(.+)$/);
      if (ul) {
        if (inOl) { html.push("</ol>"); inOl = false; }
        if (!inUl) { html.push("<ul>"); inUl = true; }
        html.push(`<li>${inline(ul[1])}</li>`);
        continue;
      }
      const ol = t.match(/^(\d+)[.)]\s+(.+)$/);
      if (ol) {
        if (inUl) { html.push("</ul>"); inUl = false; }
        if (!inOl) { html.push("<ol>"); inOl = true; }
        html.push(`<li>${inline(ol[2])}</li>`);
        continue;
      }
      closeLists();
      html.push(`<p>${inline(t)}</p>`);
    }
    closeLists();
    return html.join("") || `<p>${esc(text)}</p>`;
  }

  async function api(method, url, body) {
    const opts = { method, headers: {} };
    if (body instanceof FormData) opts.body = body;
    else if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    let data = null;
    try { data = await res.json(); } catch (_) { /* empty body */ }
    if (!res.ok) {
      const msg = (data && data.error) || `Request failed (${res.status})`;
      toast(msg, true);
      throw new Error(msg);
    }
    return data;
  }

  function toast(msg, isErr = false) {
    const el = document.createElement("div");
    el.className = "toast" + (isErr ? " err" : "");
    el.textContent = msg;
    document.getElementById("toasts").appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  /* Works over plain http too (navigator.clipboard needs a secure context). */
  async function copyText(text) {
    const s = String(text ?? "");
    if (navigator.clipboard?.writeText && window.isSecureContext) {
      await navigator.clipboard.writeText(s);
      return;
    }
    const ta = document.createElement("textarea");
    ta.value = s;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;left:-9999px;top:0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
    } finally {
      ta.remove();
    }
  }

  /* ---- Undo for deletes. The server answers every delete with {undo: {id, label, kind}} and keeps the
     items in a recycle bin for 14 days. offerUndo(res) shows a toast with an Undo button (Ctrl+Z works too).
     { persist: true } is for deletes that navigate away: the toast appears on the next page. */
  function showUndo(u, onDone) {
    const el = document.createElement("div");
    el.className = "toast undo";
    el.innerHTML = `<span>Deleted ${esc(u.kind)} “${esc(u.label)}”</span><button type="button" class="toast-btn">Undo</button>`;
    document.getElementById("toasts").appendChild(el);
    const timer = setTimeout(() => el.remove(), 12000);
    el.querySelector("button").addEventListener("click", async () => {
      clearTimeout(timer);
      try {
        const r = await api("POST", `/api/undo/${u.id}`);
        el.remove();
        toast(r.skipped ? `Restored (${r.skipped} part${r.skipped > 1 ? "s" : ""} couldn't be)` : "Restored");
        if (onDone) onDone(); else setTimeout(() => location.reload(), 500);
      } catch (_) { el.remove(); /* error toast already shown */ }
    });
  }
  function offerUndo(res, o = {}) {
    const u = res && res.undo;
    if (!u) return;
    if (o.persist) sessionStorage.setItem("studio.undo", JSON.stringify({ ...u, at: Date.now() }));
    else showUndo(u, o.onDone);
  }
  function resumeUndo() {
    let u = null;
    try { u = JSON.parse(sessionStorage.getItem("studio.undo") || "null"); } catch (_) { /* ignore */ }
    sessionStorage.removeItem("studio.undo");
    if (u && Date.now() - u.at < 60000) showUndo(u);
  }
  document.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.key.toLowerCase() !== "z") return;
    if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) || document.activeElement.isContentEditable) return;
    const b = document.querySelector("#toasts .toast.undo button");
    if (b) { e.preventDefault(); b.click(); }
  });

  /* Themed confirm — replaces window.confirm so it matches the app UI.
     askConfirm({title, message, confirmLabel, danger}).then(ok => ...) */
  function askConfirm(o) {
    const opts = typeof o === "string" ? { message: o } : (o || {});
    return new Promise((resolve) => {
      const back = document.createElement("div");
      back.className = "modal-back confirm-back";
      back.innerHTML = `
        <div class="modal confirm-modal" role="alertdialog" aria-modal="true" aria-labelledby="cfm-title">
          <div class="modal-head"><h3 id="cfm-title">${esc(opts.title || "Are you sure?")}</h3></div>
          <div class="modal-body"><p class="confirm-msg">${esc(opts.message || "")}</p></div>
          <div class="modal-foot">
            <span class="spacer"></span>
            <button class="btn ghost" data-no>Cancel</button>
            <button class="btn ${opts.danger === false ? "primary" : "danger solid"}" data-yes autofocus>
              ${esc(opts.confirmLabel || "Delete")}
            </button>
          </div>
        </div>`;
      document.body.appendChild(back);
      const done = (ok) => {
        back.remove();
        document.removeEventListener("keydown", onKey);
        resolve(ok);
      };
      const onKey = (e) => {
        if (e.key === "Escape") done(false);
        if (e.key === "Enter") done(true);
      };
      document.addEventListener("keydown", onKey);
      back.addEventListener("mousedown", (e) => { if (e.target === back) done(false); });
      back.querySelector("[data-no]").addEventListener("click", () => done(false));
      back.querySelector("[data-yes]").addEventListener("click", () => done(true));
      back.querySelector("[data-yes]").focus();
    });
  }

  /* openModal({title, html, saveLabel, onSave(el) -> false to keep open, onDelete, deleteLabel, width}) */
  function openModal(o) {
    const back = document.createElement("div");
    back.className = "modal-back";
    back.innerHTML = `
      <div class="modal" role="dialog" aria-modal="true" ${o.width ? `style="width:min(${o.width}px,100%)"` : ""}>
        <div class="modal-head"><h3>${esc(o.title)}</h3>
          <button class="icon-btn" data-close aria-label="Close">✕</button></div>
        <div class="modal-body">${o.html}</div>
        <div class="modal-foot">
          ${o.onDelete ? `<button class="btn danger" data-delete>${esc(o.deleteLabel || "Delete")}</button>` : ""}
          <span class="spacer"></span>
          <button class="btn ghost" data-close>Cancel</button>
          ${o.onSave ? `<button class="btn primary" data-save>${esc(o.saveLabel || "Save")}</button>` : ""}
        </div>
      </div>`;
    document.body.appendChild(back);
    let closed = false;
    const close = () => {
      if (closed) return;
      closed = true;
      back.remove();
      document.removeEventListener("keydown", onKey);
      if (o.onClose) o.onClose();
    };
    const onKey = (e) => {
      // only the top-most dialog reacts, so Esc on a confirm or nested dialog doesn't close the one beneath
      if (e.key !== "Escape") return;
      const stack = document.querySelectorAll(".modal-back");
      if (stack[stack.length - 1] === back) close();
    };
    document.addEventListener("keydown", onKey);
    back.addEventListener("mousedown", (e) => { if (e.target === back) close(); });
    back.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", close));
    const save = back.querySelector("[data-save]");
    const submit = async () => {
      save.disabled = true;
      try { if ((await o.onSave(back)) !== false) close(); } catch (_) { /* toast already shown */ }
      save.disabled = false;
    };
    if (save) save.addEventListener("click", submit);
    back.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.tagName === "INPUT" && save) { e.preventDefault(); submit(); }
    });
    const del = back.querySelector("[data-delete]");
    if (del) del.addEventListener("click", async () => {
      const ok = await askConfirm({
        title: o.deleteTitle || "Delete?",
        message: o.confirmDelete || "Delete this item?",
        confirmLabel: o.deleteLabel || "Delete",
      });
      if (!ok) return;
      try { await o.onDelete(back); close(); } catch (_) { /* toast shown */ }
    });
    const first = back.querySelector("input:not([type=color]),textarea,select");
    if (first) first.focus();
    return { el: back, close };
  }

  /* ---- small formatting helpers shared by the board, audio panel and timer */
  const fmtClock = (s) => {            // 83 -> 1:23
    if (!isFinite(s) || s < 0) s = 0;
    return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  };
  const fmtHMS = (s) => {              // 3725 -> 1:02:05
    s = Math.max(0, Math.floor(s));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
    return `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}`;
  };
  const fmtHours = (s) => {            // 8100 -> 2h 15m
    s = Math.max(0, Math.round(s / 60));
    if (s < 1) return "0m";
    const h = Math.floor(s / 60), m = s % 60;
    return h ? (m ? `${h}h ${m}m` : `${h}h`) : `${m}m`;
  };
  const timeAgo = (iso) => {           // "2026-12-10" -> "6d ago"
    const d = new Date(iso.length > 10 ? iso : iso + "T00:00:00");
    const days = Math.floor((Date.now() - d.getTime()) / 86400000);
    if (days <= 0) return "today";
    if (days === 1) return "yesterday";
    if (days < 30) return `${days}d ago`;
    if (days < 365) return `${Math.floor(days / 30)}mo ago`;
    return `${Math.floor(days / 365)}y ago`;
  };

  /* ---- project modal (used by the sidebar "New project" button and the board header) */
  const PROJECT_TYPES = ["Album", "EP", "Single", "Collection", "Other"];
  const IMG_ICON = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/></svg>';
  function projectModal(p) {
    const isNew = !p;
    p = p || { name: "", artist: "", type: "Album", colour: getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#c8402f", notes: "", upc: "", release_date: "", archived: false, cover_url: null };
    let pendingCover = null;
    let removeCover = false;
    const m = openModal({
      title: isNew ? "New project" : "Edit project",
      width: 540,
      html: `
        <div class="proj-top">
          <div class="cover-pick" id="coverPick" title="Click, or drop an image">
            <div class="cover-img" id="coverImg">${p.cover_url ? `<img src="${esc(p.cover_url)}" alt="">` : IMG_ICON}</div>
            <span class="cover-hint">Artwork</span>
            <input type="file" id="coverFile" accept="image/*" hidden>
          </div>
          <div class="proj-fields">
            <label class="field"><span class="lbl">Name</span><input class="input" name="name" value="${esc(p.name)}" placeholder="e.g. Neon Provenance"></label>
            <div class="row">
              <label class="field"><span class="lbl">Artist</span><input class="input" name="artist" value="${esc(p.artist)}"></label>
              <label class="field"><span class="lbl">Type</span><select class="input" name="type">
                ${PROJECT_TYPES.map((t) => `<option ${t === p.type ? "selected" : ""}>${t}</option>`).join("")}</select></label>
              <label class="field" style="flex:0 0 4rem"><span class="lbl">Colour</span><input type="color" name="colour" value="${esc(p.colour)}"></label>
            </div>
          </div>
        </div>
        <div class="cover-actions" id="coverActions" ${p.cover_url ? "" : "hidden"}><button type="button" class="linkish" id="coverRemove">Remove artwork</button></div>
        <div class="row">
          <label class="field"><span class="lbl">Release date</span><input class="input" type="date" name="release_date" value="${esc(p.release_date)}"></label>
          <label class="field"><span class="lbl">UPC / barcode</span><input class="input" name="upc" inputmode="numeric" maxlength="14" value="${esc(p.upc)}" placeholder="12–13 digits"></label>
        </div>
        <label class="field"><span class="lbl">Notes</span><textarea class="input" name="notes">${esc(p.notes)}</textarea></label>
        ${isNew ? "" : `
        <div class="archive-box">
          <div><b>${p.archived ? "This project is archived" : "Finished with this project?"}</b>
            <div class="muted">${p.archived ? "It is hidden from the side menu and “All tracks”. Restore it to bring it back." : "Archiving hides it from the side menu and “All tracks”. Nothing is deleted."}</div></div>
          <button type="button" class="btn" id="archiveBtn">${p.archived ? "Restore" : "Archive"}</button>
        </div>`}`,
      saveLabel: isNew ? "Create project" : "Save",
      onDelete: isNew ? null : async () => { offerUndo(await api("DELETE", `/api/projects/${p.id}`), { persist: true }); location.href = "/projects/"; },
      deleteLabel: "Delete project",
      confirmDelete: "Delete this project? Its tracks are kept and become unassigned.",
      onSave: async (el) => {
        const v = (n) => el.querySelector(`[name=${n}]`).value;
        if (!v("name").trim()) { toast("Give the project a name", true); return false; }
        const body = {
          name: v("name"), artist: v("artist"), type: v("type"), colour: v("colour"), notes: v("notes"),
          upc: v("upc"), release_date: v("release_date"),
        };
        const saved = isNew ? await api("POST", "/api/projects", body) : await api("PUT", `/api/projects/${p.id}`, body);
        if (pendingCover) {
          const fd = new FormData(); fd.append("file", pendingCover);
          await api("POST", `/api/projects/${saved.id}/cover`, fd);
        } else if (removeCover && !isNew) {
          await api("DELETE", `/api/projects/${saved.id}/cover`);
        }
        location.href = `/projects/${saved.id}`;
      },
    });
    const el = m.el;
    const img = el.querySelector("#coverImg");
    const fileIn = el.querySelector("#coverFile");
    const actions = el.querySelector("#coverActions");
    const setCover = (file) => {
      if (!file || !file.type.startsWith("image/")) return toast("Choose an image file", true);
      pendingCover = file; removeCover = false;
      img.innerHTML = `<img src="${URL.createObjectURL(file)}" alt="">`;
      actions.hidden = false;
    };
    const pick = el.querySelector("#coverPick");
    pick.addEventListener("click", () => fileIn.click());
    fileIn.addEventListener("change", () => setCover(fileIn.files[0]));
    pick.addEventListener("dragover", (e) => { e.preventDefault(); pick.classList.add("over"); });
    pick.addEventListener("dragleave", () => pick.classList.remove("over"));
    pick.addEventListener("drop", (e) => { e.preventDefault(); pick.classList.remove("over"); setCover(e.dataTransfer.files[0]); });
    el.querySelector("#coverRemove").addEventListener("click", () => {
      pendingCover = null; fileIn.value = ""; removeCover = !!p.cover_url;
      img.innerHTML = IMG_ICON; actions.hidden = true;
    });
    const ab = el.querySelector("#archiveBtn");
    if (ab) ab.addEventListener("click", async () => {
      await api("PUT", `/api/projects/${p.id}`, { archived: !p.archived });
      toast(p.archived ? "Project restored" : "Project archived");
      location.href = p.archived ? `/projects/${p.id}` : "/projects/";
    });
    return m;
  }

  /* ---- sidebar: collapsible sections / groups, remembered in localStorage */
  function initNav() {
    const store = JSON.parse(localStorage.getItem("nav") || "{}");
    document.querySelectorAll("[data-collapse]").forEach((el) => {
      const key = el.dataset.collapse;
      if (el.classList.contains("nav-section")) {
        if (store[key] === false) el.classList.add("collapsed");
        el.querySelector(".nav-section-head").addEventListener("click", () => {
          el.classList.toggle("collapsed");
          store[key] = !el.classList.contains("collapsed");
          localStorage.setItem("nav", JSON.stringify(store));
        });
      } else {
        // groups: stay open on their own pages, otherwise restore last state
        if (!el.classList.contains("open") && store[key] === true) el.classList.add("open");
        el.querySelector(".nav-toggle").addEventListener("click", () => {
          el.classList.toggle("open");
          store[key] = el.classList.contains("open");
          localStorage.setItem("nav", JSON.stringify(store));
        });
      }
    });
    const arch = document.querySelector(".nav-archived-toggle");
    if (arch) arch.addEventListener("click", () => arch.parentElement.classList.toggle("open"));
    const np = document.getElementById("navNewProject");
    if (np) np.addEventListener("click", () => projectModal());
    const nt = document.getElementById("navToggle");
    if (nt) nt.addEventListener("click", () => document.body.classList.toggle("nav-open"));
  }
  document.addEventListener("DOMContentLoaded", () => { initNav(); resumeUndo(); });

  /* ---- desktop bridge (pywebview). In a normal browser this stays null and callers fall back. */
  const desktopApi = () => (window.pywebview && window.pywebview.api && window.pywebview.api.open_path ? window.pywebview.api : null);
  // desktop(cb): calls cb(api) now if running in the desktop app, or as soon as the bridge is ready.
  const desktop = (cb) => {
    const now = desktopApi();
    if (now) { cb(now); return; }
    window.addEventListener("pywebviewready", () => { const a = desktopApi(); if (a) cb(a); }, { once: true });
  };

  // Sidebar Exit — desktop only; same as tray → Quit (window close alone only hides to tray).
  desktop((d) => {
    const wrap = document.getElementById("navQuitWrap");
    const btn = document.getElementById("navQuit");
    if (!wrap || !btn || typeof d.quit !== "function") return;
    wrap.hidden = false;
    btn.addEventListener("click", async () => {
      const ok = await askConfirm({
        title: "Quit Studio Portal?",
        message: "This closes the app completely (same as Quit in the system tray). Closing the window alone only hides it to the tray.",
        confirmLabel: "Quit",
        danger: true,
      });
      if (!ok) return;
      if (typeof Studio.stopAudio === "function") Studio.stopAudio();
      try { await d.quit(); } catch (_) { /* window is closing */ }
    });
  });

  /* Manual RAG status line (already escaped). Poll while status === "pending". */
  function indexStatusHtml(m) {
    if (m.status === "ready") {
      const pages = m.pages || 0;
      return `${pages} page${pages === 1 ? "" : "s"}, ${m.chunk_count || 0} chunks`;
    }
    if (m.status === "pending") {
      const total = m.chunk_count || 0;
      if (total > 0) return `Indexing… ${m.index_done || 0}/${total}`;
      return "Extracting…";
    }
    return `Error: ${esc(m.error || "failed")}`;
  }

  return { esc, formatMd, api, toast, copyText, offerUndo, openModal, askConfirm, projectModal, PROJECT_TYPES, fmtClock, fmtHMS, fmtHours, timeAgo, desktop, desktopApi, indexStatusHtml };
})();
