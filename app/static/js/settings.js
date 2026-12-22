/* Settings page: tabs, live theme editor, stage manager, plug-in import. */
(() => {
  const { api, toast, esc, askConfirm, indexStatusHtml, copyText } = Studio;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];

  /* ---------------- tabs (deep-linkable: /settings#stages) ---------------- */
  function showTab(name) {
    if (!$(`#tab-${name}`)) name = "appearance";
    $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
    $$(".tab-panel").forEach((p) => (p.hidden = p.id !== `tab-${name}`));
    history.replaceState(null, "", "#" + name);
  }
  $$(".tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));
  showTab(location.hash.slice(1) || "appearance");

  /* ---------------- appearance ---------------- */
  const { presets, keys } = THEME;
  const root = document.documentElement;
  let saved = JSON.parse(JSON.stringify(THEME.current));
  let st = JSON.parse(JSON.stringify(saved));
  const DENSITY = { compact: 0.8, comfortable: 1, spacious: 1.25 };

  const lum = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const colour = (k) => st.overrides[k] || presets[st.preset][k];

  /* Live preview = set the same variables inline on <html> (beats the server <style>). */
  function apply() {
    for (const k of Object.keys(keys)) root.style.setProperty(`--${k}`, colour(k));
    root.style.setProperty("--accent-text", lum(colour("accent")) < 0.4 ? "#ffffff" : "#16120a");
    root.style.setProperty("--radius", st.radius + "px");
    root.style.setProperty("--fs", (14 * st.font_scale).toFixed(2) + "px");
    root.style.setProperty("--density", DENSITY[st.density]);
    root.style.colorScheme = lum(colour("bg")) < 0.4 ? "dark" : "light";
    syncControls();
  }

  function syncControls() {
    $$(".preset").forEach((b) => b.classList.toggle("active", b.dataset.preset === st.preset));
    $$(".colour-row").forEach((row) => {
      const k = row.dataset.key;
      $("input", row).value = colour(k);
      $("code", row).textContent = colour(k);
      row.classList.toggle("changed", k in st.overrides);
    });
    $("#radius").value = st.radius; $("#radiusOut").textContent = st.radius + "px";
    $("#fontScale").value = st.font_scale; $("#fontScaleOut").textContent = Math.round(st.font_scale * 100) + "%";
    $$("#density button").forEach((b) => b.classList.toggle("active", b.dataset.v === st.density));
  }

  $$(".preset").forEach((b) => b.addEventListener("click", () => {
    st.preset = b.dataset.preset;
    st.overrides = {};            // a fresh theme starts clean
    apply();
  }));
  $$(".colour-row").forEach((row) => {
    const k = row.dataset.key;
    $("input", row).addEventListener("input", (e) => {
      if (e.target.value === presets[st.preset][k]) delete st.overrides[k];
      else st.overrides[k] = e.target.value;
      apply();
    });
    $(".reset", row).addEventListener("click", () => { delete st.overrides[k]; apply(); });
  });
  $("#radius").addEventListener("input", (e) => { st.radius = +e.target.value; apply(); });
  $("#fontScale").addEventListener("input", (e) => { st.font_scale = +e.target.value; apply(); });
  $$("#density button").forEach((b) => b.addEventListener("click", () => { st.density = b.dataset.v; apply(); }));

  $("#saveTheme").addEventListener("click", async () => {
    const r = await api("PUT", "/api/appearance", st);
    saved = JSON.parse(JSON.stringify(r.appearance)); st = JSON.parse(JSON.stringify(saved));
    toast("Appearance saved");
  });
  $("#discardTheme").addEventListener("click", () => { st = JSON.parse(JSON.stringify(saved)); apply(); });
  $("#resetTheme").addEventListener("click", async () => {
    if (!(await askConfirm({
      title: "Reset appearance?",
      message: "All theme colours, radius and density go back to the Session Flow defaults.",
      confirmLabel: "Reset",
      danger: true,
    }))) return;
    const r = await api("DELETE", "/api/appearance");
    saved = JSON.parse(JSON.stringify(r.appearance)); st = JSON.parse(JSON.stringify(saved));
    apply(); toast("Reset to default");
  });
  syncControls();

  /* ---------------- stages ---------------- */
  const list = $("#stageList");
  Sortable.create(list, {
    handle: ".handle", animation: 150, ghostClass: "sortable-ghost",
    onEnd: async () => {
      await api("POST", "/api/stages/reorder", { ids: $$(".stage-row", list).map((r) => +r.dataset.id) });
      toast("Order saved");
    },
  });
  const saveStage = async (row) => {
    const name = $("input.input", row).value.trim();
    if (!name) return toast("A stage needs a name", true);
    await api("PUT", `/api/stages/${row.dataset.id}`, { name, colour: $("input[type=color]", row).value });
  };
  list.addEventListener("change", (e) => { const row = e.target.closest(".stage-row"); if (row) saveStage(row); });
  list.addEventListener("click", async (e) => {
    const del = e.target.closest("[data-del]");
    if (!del) return;
    const row = del.closest(".stage-row");
    if (!(await askConfirm({
      title: "Delete stage?",
      message: "Any tracks in this stage move to the first remaining stage.",
      confirmLabel: "Delete stage",
    }))) return;
    await api("DELETE", `/api/stages/${row.dataset.id}`);
    row.remove();
  });
  $("#addStage").addEventListener("click", async () => {
    const name = $("#newStageName").value.trim();
    if (!name) return toast("Enter a stage name", true);
    const s = await api("POST", "/api/stages", { name, colour: $("#newStageColour").value });
    const row = document.createElement("div");
    row.className = "stage-row"; row.dataset.id = s.id;
    row.innerHTML = `<span class="handle" title="Drag to reorder">${$(".stage-row .handle")?.innerHTML || "⋮⋮"}</span>
      <input type="color" value="${esc(s.colour)}" aria-label="Colour">
      <input class="input" value="${esc(s.name)}" maxlength="40" aria-label="Stage name">
      <button class="icon-btn" data-del title="Delete stage">✕</button>`;
    list.appendChild(row);
    $("#newStageName").value = "";
    toast("Stage added");
  });
  $("#newStageName").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#addStage").click(); });

  /* ---------------- checklist templates ---------------- */
  const tplList = $("#tplList");
  const tplCard = (t) => `
    <div class="tpl-card" data-id="${t.id}">
      <div class="tpl-head">
        <input class="input" data-name value="${esc(t.name)}" maxlength="60" aria-label="Template name">
        <span class="muted" style="white-space:nowrap">${t.items.length} items</span>
      </div>
      <textarea class="input tpl-items" data-items rows="${Math.min(14, Math.max(5, t.items.length + 1))}" placeholder="One to-do per line">${esc(t.items.join("\n"))}</textarea>
      <div class="tpl-foot">
        <button class="btn primary sm" data-save>Save</button>
        <button class="btn ghost danger sm" data-del>Delete</button>
      </div>
    </div>`;
  async function loadTemplates() {
    const list = await api("GET", "/api/templates");
    tplList.innerHTML = list.length ? list.map(tplCard).join("") : `<div class="empty">No templates yet.</div>`;
  }
  tplList.addEventListener("click", async (e) => {
    const card = e.target.closest(".tpl-card");
    if (!card) return;
    const id = card.dataset.id;
    if (e.target.closest("[data-save]")) {
      const name = $("[data-name]", card).value.trim();
      if (!name) return toast("A template needs a name", true);
      const items = $("[data-items]", card).value.split("\n").map((x) => x.trim()).filter(Boolean);
      const t = await api("PUT", `/api/templates/${id}`, { name, items });
      card.outerHTML = tplCard(t);
      toast("Template saved");
    } else if (e.target.closest("[data-del]")) {
      if (!(await askConfirm({ title: "Delete template?", message: "Tracks that already used it keep their checklist.", confirmLabel: "Delete template" }))) return;
      const res = await api("DELETE", `/api/templates/${id}`);
      card.remove();
      Studio.offerUndo(res, { onDone: loadTemplates });
    }
  });
  $("#tplAdd").addEventListener("click", async () => {
    const t = await api("POST", "/api/templates", { name: "New template", items: [] });
    if (tplList.querySelector(".empty")) tplList.innerHTML = "";
    tplList.insertAdjacentHTML("beforeend", tplCard(t));
    const card = tplList.lastElementChild;
    card.scrollIntoView({ block: "center" });
    const n = $("[data-name]", card); n.focus(); n.select();
  });
  loadTemplates();

  /* ---------------- plug-in import ---------------- */
  const reportInput = $("#reportFile");
  const reportName = $("#reportFileName");
  let reportPath = "";  // set by desktop native picker; otherwise the file input is used
  const hasReport = () => !!(reportPath || reportInput.files[0]);
  const setReportLabel = (name) => {
    reportName.textContent = name || "No file chosen";
    reportName.classList.toggle("has-file", !!name);
  };
  $("#pickReport").addEventListener("click", () => {
    const d = Studio.desktopApi();
    if (!d) { reportInput.click(); return; }
    d.choose_file("txt").then((r) => {
      if (!r) return;
      reportPath = r.path;
      reportInput.value = "";
      setReportLabel(r.path.split(/[/\\]/).pop());
    });
  });
  reportInput.addEventListener("change", () => {
    const f = reportInput.files[0];
    reportPath = "";
    setReportLabel(f ? f.name : "");
  });
  const reimportBtn = $("#reimportReport");
  const lastReportHint = $("#lastReportHint");
  let lastReportPath = "";
  const showLastReport = (info) => {
    lastReportPath = info && info.exists ? info.path : "";
    if (reimportBtn) reimportBtn.hidden = !lastReportPath;
    if (lastReportHint) {
      lastReportHint.hidden = !lastReportPath;
      lastReportHint.textContent = lastReportPath ? `Last report: ${info.filename}` : "";
    }
  };
  if (reimportBtn) {
    api("GET", "/api/plugins/last-report").then(showLastReport).catch(() => {});
    reimportBtn.addEventListener("click", () => {
      if (!lastReportPath) return toast("The last report file is no longer there", true);
      reportPath = lastReportPath;
      reportInput.value = "";
      setReportLabel(lastReportPath.split(/[/\\]/).pop());
      $("#importBtn").click();
    });
  }
  const prevBox = $("#importPreview");
  const importBody = (mode) => reportPath
    ? api("POST", `/api/plugins/import-from-path?mode=${mode}`, { path: reportPath })
    : api("POST", `/api/plugins/import?mode=${mode}`, (() => { const fd = new FormData(); fd.append("file", reportInput.files[0]); return fd; })());
  const section = (title, items, fmt, cls = "") => items.length
    ? `<details class="imp-sec ${cls}" ${items.length <= 12 ? "open" : ""}><summary><b>${title}</b> <span class="tagchip">${items.length}</span></summary><ul class="plain-list tight">${items.slice(0, 300).map(fmt).join("")}${items.length > 300 ? `<li class="muted">…and ${items.length - 300} more</li>` : ""}</ul></details>` : "";
  $("#importBtn").addEventListener("click", async () => {
    if (!hasReport()) return toast("Choose the Plug-in report.txt first", true);
    $("#importBtn").disabled = true;
    try {
      const r = await importBody("preview");
      const nothing = !r.new.length && !r.changed.length && !r.missing.length && !r.restored.length;
      prevBox.hidden = false;
      prevBox.innerHTML = `
        <h3 style="margin:0 0 .4rem">What would change</h3>
        <p class="muted" style="margin-top:0">${r.found} plug-ins in the report · ${r.unchanged} unchanged.${r.already_missing ? ` ${r.already_missing} were already missing.` : ""} <b>Nothing has been changed yet.</b></p>
        ${nothing ? `<div class="empty" style="padding:1rem">The catalogue already matches this report.</div>` : ""}
        ${section("New plug-ins", r.new, (p) => `<li>${esc(p.name)} <span class="muted">${esc(p.vendor)} · ${esc(p.kind)}</span></li>`, "ok")}
        ${section("Updated", r.changed, (p) => `<li>${esc(p.name)} <span class="muted">${esc(p.changes.join("; "))}</span></li>`)}
        ${section("No longer in the report (will be flagged “Missing”, not deleted)", r.missing, (p) => `<li>${esc(p.name)} <span class="muted">${esc(p.vendor)}</span></li>`, "warn")}
        ${section("Back again", r.restored, (p) => `<li>${esc(p.name)} <span class="muted">${esc(p.vendor)}</span></li>`)}
        ${section("Blocklisted by Cubase", r.blocklisted, (p) => `<li>${esc(p.name)}</li>`, "warn")}
        <div class="imp-actions"><button class="btn primary" id="applyImport">Apply import</button><button class="btn ghost" id="cancelImport">Cancel</button></div>`;
      $("#cancelImport").addEventListener("click", () => { prevBox.hidden = true; prevBox.innerHTML = ""; });
      $("#applyImport").addEventListener("click", async (e) => {
        e.target.disabled = true;
        const done = await importBody("apply");
        prevBox.hidden = true; prevBox.innerHTML = "";
        $("#importResult").innerHTML = `Imported: ${done.added} new, ${done.updated} updated, ${done.missing.length} flagged missing, ${done.restored.length} restored. <a href="/plugins/reports#imports">See the history</a>.`;
        toast("Import complete");
        if (reportPath) showLastReport({ exists: true, path: reportPath, filename: reportPath.split(/[/\\]/).pop() });
      });
    } finally { $("#importBtn").disabled = false; }
  });
  $("#retagBtn").addEventListener("click", async () => {
    const r = await api("POST", "/api/plugins/retag");
    let msg = `${r.updated} updated`;
    if (r.filled) msg += `, ${r.filled} newly tagged`;
    if (r.untagged) msg += `, ${r.untagged} still untagged`;
    $("#retagResult").textContent = msg + ".";
  });

  /* ---------------- assistant ---------------- */
  let asState = { providers: [], presets: [], embedding_provider_id: "", active_chat_id: "" };
  const asModelsById = {};
  const fillModelSelect = (sel, models, current, { preferEmbed = false } = {}) => {
    if (!sel) return;
    const ids = Array.isArray(models) ? models.slice() : [];
    const cur = (current || "").trim();
    if (cur && !ids.includes(cur)) ids.unshift(cur);
    let preferred = cur;
    if (!preferred && preferEmbed) preferred = ids.find((m) => /embed/i.test(m)) || "";
    if (!preferred && ids.length) preferred = ids[0];
    if (!ids.length) {
      sel.innerHTML = `<option value="${esc(cur)}">${cur ? esc(cur) : "Test connection to load models"}</option>`;
      sel.disabled = !cur;
      return;
    }
    sel.disabled = false;
    sel.innerHTML = ids.map((m) =>
      `<option value="${esc(m)}"${m === preferred ? " selected" : ""}>${esc(m)}</option>`
    ).join("");
  };
  const providerCard = (p) => {
    const models = asModelsById[p.id] || [];
    return `<div class="as-provider" data-pid="${esc(p.id)}">
      <div class="as-provider-head">
        <input class="input grow as-name" value="${esc(p.name || "")}" spellcheck="false" aria-label="Server name">
        <span class="as-kind">${p.kind === "cloud" ? "Cloud" : "Local"}</span>
        <button class="btn sm ghost as-remove" type="button">Remove</button>
      </div>
      <label class="field"><span class="lbl">Base URL</span>
        <input class="input as-url" spellcheck="false" value="${esc(p.base_url || "")}" placeholder="http://127.0.0.1:8888/v1">
        <span class="muted" style="font-size:.8rem">${p.api === "anthropic"
          ? "Claude Messages API. Include <code>/v1</code>. Paste an Anthropic key (<code>sk-ant-…</code>). Embeddings stay on the server above."
          : "Include <code>/v1</code>. Local LAN is fine. Cloud examples: OpenAI, OpenRouter, Groq."}</span></label>
      <label class="field"><span class="lbl">Chat model</span>
        <select class="input as-model"></select></label>
      <label class="field"><span class="lbl">API key <span class="muted">(optional for some local servers)</span></span>
        <input class="input as-key" type="password" autocomplete="off" spellcheck="false" value="${esc(p.api_key || "")}" placeholder="Leave blank if the server doesn’t need one"></label>
      <p class="muted as-key-hint" style="margin-top:-.4rem;font-size:.8rem"${p.has_key ? "" : " hidden"}>A key is saved. Leave the field as-is to keep it, or clear it to remove.</p>
      <div class="btn-row">
        <button class="btn as-test" type="button">Save &amp; test</button>
        <span class="muted as-test-result" style="font-size:.85rem"></span>
      </div>
    </div>`;
  };
  const paintAssistant = (st) => {
    asState = {
      providers: Array.isArray(st.providers) ? st.providers : [],
      presets: Array.isArray(st.presets) ? st.presets : [],
      embedding_provider_id: st.embedding_provider_id || "",
      active_chat_id: st.active_chat_id || "",
    };
    $("#asEnabled").checked = !!st.enabled;
    $("#asWebSearch").checked = !!st.web_search;
    const presetSel = $("#asPreset");
    presetSel.innerHTML = (asState.presets.length ? asState.presets : [
      { id: "custom", name: "Custom server", kind: "cloud", base_url: "" },
    ]).map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")
      + `<option value="custom">Custom server</option>`;
    $("#asProviders").innerHTML = asState.providers.map(providerCard).join("")
      || `<p class="muted">Add a local or cloud chat server to get started.</p>`;
    $$(".as-provider").forEach((card) => {
      const p = asState.providers.find((x) => x.id === card.dataset.pid) || {};
      fillModelSelect(card.querySelector(".as-model"), asModelsById[p.id] || [], p.model || "");
    });
    const embedSel = $("#asEmbedProvider");
    const embedChoices = asState.providers.filter((p) => p.api !== "anthropic" || p.id === asState.embedding_provider_id);
    embedSel.innerHTML = (embedChoices.length ? embedChoices : asState.providers).map((p) =>
      `<option value="${esc(p.id)}"${p.id === asState.embedding_provider_id ? " selected" : ""}>${esc(p.name)}</option>`
    ).join("");
    const embedProv = asState.providers.find((p) => p.id === asState.embedding_provider_id) || asState.providers[0] || {};
    fillModelSelect(
      $("#asEmbedModel"),
      asModelsById[embedProv.id] || [],
      st.embedding_model || embedProv.embedding_model || "",
      { preferEmbed: true },
    );
  };
  const readProviders = () => $$(".as-provider").map((card) => {
    const prev = asState.providers.find((p) => p.id === card.dataset.pid) || {};
    const modelSel = card.querySelector(".as-model");
    const url = card.querySelector(".as-url").value.trim();
    let api = prev.api || "openai";
    if (/api\.anthropic\.com/i.test(url)) api = "anthropic";
    else if ((prev.base_url || "") !== url && !/anthropic/i.test(url)) api = "openai";
    return {
      id: card.dataset.pid,
      name: card.querySelector(".as-name").value.trim(),
      kind: prev.kind || "local",
      api,
      base_url: url,
      model: modelSel.disabled ? (prev.model || "") : modelSel.value.trim(),
      embedding_model: prev.embedding_model || "",
      api_key: card.querySelector(".as-key").value,
    };
  });
  const assistantBody = () => {
    const providers = readProviders();
    const embedId = $("#asEmbedProvider").value || asState.embedding_provider_id;
    const embedModel = $("#asEmbedModel").disabled ? "" : $("#asEmbedModel").value.trim();
    providers.forEach((p) => {
      if (p.id === embedId && embedModel) p.embedding_model = embedModel;
    });
    return {
      enabled: $("#asEnabled").checked,
      web_search: $("#asWebSearch").checked,
      providers,
      embedding_provider_id: embedId,
      active_chat_id: asState.active_chat_id || embedId,
      embedding_model: embedModel,
    };
  };
  const loadAssistant = () => api("GET", "/api/assistant").then(paintAssistant);
  $("#asSave").addEventListener("click", async () => {
    const saved = await api("PUT", "/api/assistant", assistantBody());
    paintAssistant(saved);
    $("#asTestResult").textContent = "";
    toast("Assistant settings saved");
  });
  $("#asAddProvider").addEventListener("click", () => {
    const presetId = $("#asPreset").value;
    const preset = (asState.presets || []).find((p) => p.id === presetId) || {
      name: "Custom server", kind: "cloud", api: "openai", base_url: "https://",
    };
    const providers = readProviders();
    providers.push({
      id: `new-${Date.now()}`,
      name: preset.name,
      kind: preset.kind || "cloud",
      api: preset.api || "openai",
      base_url: preset.base_url || "",
      model: "",
      embedding_model: "",
      api_key: "",
      has_key: false,
    });
    paintAssistant({
      ...assistantBody(),
      providers,
      presets: asState.presets,
      embedding_model: $("#asEmbedModel").value,
      enabled: $("#asEnabled").checked,
      web_search: $("#asWebSearch").checked,
    });
  });
  $("#asProviders").addEventListener("click", async (e) => {
    const card = e.target.closest(".as-provider");
    if (!card) return;
    if (e.target.closest(".as-remove")) {
      const providers = readProviders().filter((p) => p.id !== card.dataset.pid);
      if (!providers.length) return toast("Keep at least one chat server", true);
      const embedId = $("#asEmbedProvider").value === card.dataset.pid ? providers[0].id : $("#asEmbedProvider").value;
      paintAssistant({
        ...assistantBody(),
        providers,
        presets: asState.presets,
        embedding_provider_id: embedId,
        embedding_model: $("#asEmbedModel").value,
        enabled: $("#asEnabled").checked,
        web_search: $("#asWebSearch").checked,
      });
      return;
    }
    const testBtn = e.target.closest(".as-test");
    if (!testBtn) return;
    const result = card.querySelector(".as-test-result");
    testBtn.disabled = true;
    result.textContent = "Saving & testing…";
    try {
      let saved = await api("PUT", "/api/assistant", assistantBody());
      const r = await api("POST", "/api/assistant/test", { provider_id: card.dataset.pid });
      result.textContent = r.message || (r.ok ? "OK" : "Failed");
      $("#asTestResult").textContent = result.textContent;
      if (r.models?.length) asModelsById[card.dataset.pid] = r.models;
      const prov = (saved.providers || []).find((p) => p.id === card.dataset.pid) || {};
      let model = prov.model || "";
      if (r.ok && r.models?.length && !model) model = r.models[0];
      if (r.ok && saved.embedding_provider_id === card.dataset.pid && r.models?.length) {
        const embed = saved.embedding_model || r.models.find((m) => /embed/i.test(m)) || "";
        saved = await api("PUT", "/api/assistant", {
          ...assistantBody(),
          providers: (assistantBody().providers || []).map((p) =>
            p.id === card.dataset.pid ? { ...p, model: model || p.model, embedding_model: embed || p.embedding_model } : p
          ),
          embedding_model: embed || saved.embedding_model,
        });
      } else if (model && model !== prov.model) {
        saved = await api("PUT", "/api/assistant", {
          ...assistantBody(),
          providers: (assistantBody().providers || []).map((p) =>
            p.id === card.dataset.pid ? { ...p, model } : p
          ),
        });
      }
      paintAssistant(saved);
      if (!r.ok) toast(r.message || "Connection failed", true);
      else toast("Connected");
    } catch (_) {
      result.textContent = "Request failed";
    } finally {
      testBtn.disabled = false;
    }
  });
  $("#asEmbedProvider")?.addEventListener("change", () => {
    const id = $("#asEmbedProvider").value;
    const p = readProviders().find((x) => x.id === id) || {};
    fillModelSelect($("#asEmbedModel"), asModelsById[id] || [], p.embedding_model || "", { preferEmbed: true });
  });
  loadAssistant();

  /* ---------------- studio manuals ---------------- */
  const studioList = $("#studioManualList");
  const CATS = [
    ["cubase", "Cubase"], ["mastering", "Mastering"], ["mixing", "Mixing"], ["general", "General"],
  ];
  let studioPoll = null;
  const stopStudioPoll = () => { if (studioPoll) { clearInterval(studioPoll); studioPoll = null; } };
  const paintDocsFolder = (docs) => {
    if (!$("#studioDocsFolder")) return;
    $("#studioDocsFolder").value = docs?.folder || "";
    $("#studioDocsWatch").checked = docs?.watch !== false;
  };
  const paintStudioManuals = (list) => {
    if (!list.length) {
      studioList.innerHTML = `<li class="muted">No studio manuals yet — scan a folder or attach a PDF.</li>`;
      return;
    }
    studioList.innerHTML = list.map((m) => {
      const st = indexStatusHtml(m);
      const catOpts = CATS.map(([v, l]) =>
        `<option value="${v}"${v === m.category ? " selected" : ""}>${l}</option>`
      ).join("");
      const watch = m.watched ? ` <span class="muted" title="${esc(m.source_path)}">· folder</span>` : "";
      return `<li data-mid="${m.id}">
        <select class="input slim" data-cat style="width:auto;min-width:7rem">${catOpts}</select>
        <span class="grow ellipsis" title="${esc(m.original_name)}">${esc(m.original_name)}${watch}</span>
        <span class="muted" style="font-size:.75rem">${st}</span>
        <button type="button" class="btn sm danger" data-del-studio>Remove</button></li>`;
    }).join("");
  };
  const loadStudioManuals = async () => {
    const r = await api("GET", "/api/studio-manuals");
    paintDocsFolder(r.docs);
    paintStudioManuals(r.manuals || []);
    const pending = (r.manuals || []).some((m) => m.status === "pending");
    if (pending && !studioPoll) {
      studioPoll = setInterval(async () => {
        try {
          const again = await api("GET", "/api/studio-manuals");
          paintStudioManuals(again.manuals || []);
          if (!(again.manuals || []).some((m) => m.status === "pending")) stopStudioPoll();
        } catch (_) { stopStudioPoll(); }
      }, 2000);
    }
    if (!pending) stopStudioPoll();
    return r;
  };
  $("#studioDocsSave")?.addEventListener("click", async () => {
    const docs = await api("PUT", "/api/studio-docs", {
      folder: $("#studioDocsFolder").value.trim(),
      watch: $("#studioDocsWatch").checked,
    });
    paintDocsFolder(docs);
    toast("Docs folder saved");
  });
  $("#studioDocsScan")?.addEventListener("click", async () => {
    $("#studioDocsScan").disabled = true;
    $("#studioDocsStatus").textContent = "Scanning…";
    try {
      await api("PUT", "/api/studio-docs", {
        folder: $("#studioDocsFolder").value.trim(),
        watch: $("#studioDocsWatch").checked,
      });
      const r = await api("POST", "/api/studio-docs/scan", {});
      paintStudioManuals(r.manuals || []);
      $("#studioDocsStatus").textContent =
        `+${r.added} new, ${r.updated} updated, ${r.unchanged} unchanged, −${r.removed}`
        + (r.errors?.length ? ` (${r.errors.length} error(s))` : "");
      toast("Folder scanned");
      if ((r.manuals || []).some((m) => m.status === "pending")) loadStudioManuals();
    } catch (_) {
      $("#studioDocsStatus").textContent = "";
    } finally {
      $("#studioDocsScan").disabled = false;
    }
  });
  Studio.desktop((d) => {
    const b = $("#studioDocsBrowse");
    if (!b) return;
    b.hidden = false;
    b.addEventListener("click", () => {
      d.choose_folder().then((p) => { if (p) $("#studioDocsFolder").value = p; });
    });
  });
  $("#studioManualPick")?.addEventListener("click", () => $("#studioManualFile").click());
  $("#studioManualFile")?.addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    $("#studioManualStatus").textContent = "Uploading…";
    try {
      const fd = new FormData();
      fd.append("file", f);
      fd.append("category", $("#studioManualCat").value);
      await api("POST", "/api/studio-manuals", fd);
      $("#studioManualStatus").textContent = "Uploaded — indexing…";
      toast("Studio manual attached");
      await loadStudioManuals();
    } catch (_) {
      $("#studioManualStatus").textContent = "";
    }
  });
  studioList?.addEventListener("change", async (e) => {
    const sel = e.target.closest("[data-cat]");
    if (!sel) return;
    const li = sel.closest("[data-mid]");
    await api("PUT", `/api/studio-manuals/${li.dataset.mid}`, { category: sel.value });
    toast("Category updated");
  });
  studioList?.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-del-studio]");
    if (!btn) return;
    const li = btn.closest("[data-mid]");
    const ok = await Studio.askConfirm({
      title: "Remove studio manual?",
      message: "Delete this PDF’s copy and search index from the portal (your original file in the docs folder is kept).",
      confirmLabel: "Remove",
    });
    if (!ok) return;
    const res = await api("DELETE", `/api/studio-manuals/${li.dataset.mid}`);
    Studio.offerUndo(res);
    await loadStudioManuals();
  });
  if (studioList) loadStudioManuals().catch(() => {
    studioList.innerHTML = `<li class="muted">Couldn’t load studio manuals.</li>`;
  });

  /* ---------------- data folder ---------------- */
  const paintDataFolder = (st) => {
    $("#dfCurrent").value = st.current || "";
    $("#dfPreferred").value = st.preferred || "";
    $("#dfDefault").textContent = st.default || "";
    let note = "";
    if (st.env_override) note = "STUDIO_INSTANCE is set in the environment — it overrides the saved preference until you unset it.";
    else if (st.pending) note = `Restart the app to switch to: ${st.pending}`;
    else if (st.preferred) note = "This folder is already in use (or will be on the next clean start).";
    else note = "Using the default location.";
    $("#dfNote").textContent = note;
  };
  const loadDataFolder = () => api("GET", "/api/data-folder").then(paintDataFolder);
  $("#dfCopy").addEventListener("click", async () => {
    const p = $("#dfCurrent").value;
    if (!p) return;
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(p);
      else {
        const ta = document.createElement("textarea");
        ta.value = p; document.body.appendChild(ta); ta.select();
        document.execCommand("copy"); ta.remove();
      }
      toast("Path copied");
    } catch (_) { toast("Couldn't copy", true); }
  });
  $("#dfSave").addEventListener("click", async () => {
    const path = $("#dfPreferred").value.trim() || null;
    paintDataFolder(await api("PUT", "/api/data-folder", { path }));
    toast(path ? "Saved — restart to use that folder" : "Cleared — restart to use the default");
  });
  $("#dfClear").addEventListener("click", async () => {
    $("#dfPreferred").value = "";
    paintDataFolder(await api("PUT", "/api/data-folder", { path: null }));
    toast("Cleared — restart to use the default");
  });
  Studio.desktop((d) => {
    $("#dfBrowse").hidden = false;
    $("#dfReveal").hidden = false;
    $("#dfBrowse").addEventListener("click", () => {
      d.choose_folder().then((p) => { if (p) $("#dfPreferred").value = p; });
    });
    $("#dfReveal").addEventListener("click", () => {
      const p = $("#dfCurrent").value.trim();
      if (!p) return toast("No folder", true);
      d.reveal(p).then((r) => { if (r && !r.ok) toast(r.error || "Couldn't open that", true); });
    });
  });
  loadDataFolder();

  /* ---------------- network bind ---------------- */
  const paintBind = (st) => {
    const cur = st.current || "127.0.0.1";
    $("#bindCurrent").value = cur === "127.0.0.1" ? "This PC only (127.0.0.1)" : cur;
    const sel = $("#bindPreferred");
    const choices = Array.isArray(st.choices) ? st.choices : [];
    const want = st.preferred || "127.0.0.1";
    sel.innerHTML = choices.map((c) =>
      `<option value="${esc(c.value)}"${c.value === want ? " selected" : ""}>${esc(c.label)}</option>`
    ).join("");
    if (want && ![...sel.options].some((o) => o.value === want)) {
      sel.insertAdjacentHTML("beforeend", `<option value="${esc(want)}" selected>${esc(want)}</option>`);
    }
    const urls = st.urls || [];
    $("#bindUrlField").hidden = !urls.length;
    $("#bindUrl").value = urls[0] || "";
    $("#bindUrlHint").textContent = urls.length > 1 ? `Also: ${urls.slice(1).join("  ")}` : (urls.length ? "Same Wi‑Fi / LAN. Windows Firewall may ask to allow Python the first time." : "");
    let note = "";
    if (st.env_override) note = "HOST is set in the environment — it overrides the saved preference until you unset it.";
    else if (st.pending) note = `Restart the app to listen on ${st.pending}.`;
    else if (st.lan) note = "LAN access is on. Anyone on this network who can open the address can use the portal.";
    else note = "Only this PC can open the portal.";
    $("#bindNote").textContent = note;
  };
  const loadBind = () => api("GET", "/api/bind").then(paintBind);
  $("#bindSave").addEventListener("click", async () => {
    paintBind(await api("PUT", "/api/bind", { bind: $("#bindPreferred").value }));
    toast("Saved — restart to apply");
  });
  $("#bindLocal").addEventListener("click", async () => {
    paintBind(await api("PUT", "/api/bind", { bind: "127.0.0.1" }));
    toast("Saved — restart for this PC only");
  });
  $("#bindCopy").addEventListener("click", async () => {
    const p = $("#bindUrl").value;
    if (!p) return;
    try {
      await copyText(p);
      toast("Address copied");
    } catch (_) { toast("Couldn't copy", true); }
  });
  loadBind();

  /* ---------------- automatic backups, recycle bin ---------------- */
  const ab = { enabled: $("#abEnabled"), every: $("#abEvery"), weekday: $("#abWeekday"), hour: $("#abHour"), keep: $("#abKeep"), folder: $("#abFolder") };
  ab.hour.innerHTML = Array.from({ length: 24 }, (_, h) => `<option value="${h}">${String(h).padStart(2, "0")}:00</option>`).join("");
  const syncWeekday = () => { $("#abWeekdayField").hidden = ab.every.value !== "weekly"; };
  ab.every.addEventListener("change", syncWeekday);
  const mb = (n) => (n / 1048576 >= 10 ? Math.round(n / 1048576) : (n / 1048576).toFixed(1)) + " MB";
  function paintAuto(st) {
    const s = st.settings;
    ab.enabled.checked = s.enabled; ab.every.value = s.every; ab.weekday.value = s.weekday;
    ab.hour.value = s.hour; ab.keep.value = s.keep; ab.folder.value = s.folder; ab.folder.placeholder = st.folder;
    syncWeekday();
    const x = st.status;
    $("#abStatus").textContent = !x ? "No backup has run yet." : x.ok ? `Last backup: ${x.at} (${x.reason}, ${mb(x.size)})` : `Last backup FAILED at ${x.at}: ${x.error}`;
    $("#abStatus").style.color = x && !x.ok ? "var(--danger)" : "";
    const total = st.files.reduce((n, f) => n + f.size, 0);
    $("#abFiles").innerHTML = st.files.length
      ? st.files.map((f) => `<li data-name="${esc(f.name)}"><span class="grow">${esc(f.at)} <span class="muted">· ${mb(f.size)}</span></span>
          <a class="btn sm" href="/api/backup/auto/${esc(f.name)}">Download</a><button class="btn sm danger" data-del>Delete</button></li>`).join("")
        + `<li class="muted">${st.files.length} backup${st.files.length > 1 ? "s" : ""}, ${mb(total)} in total — in <code>${esc(st.folder)}</code></li>`
      : `<li class="muted">None yet. Saved in <code>${esc(st.folder)}</code>.</li>`;
  }
  const autoBody = () => ({ enabled: ab.enabled.checked, every: ab.every.value, weekday: +ab.weekday.value, hour: +ab.hour.value, keep: +ab.keep.value || 7, folder: ab.folder.value });
  Studio.desktop(() => {
    const btn = $("#abBrowse");
    btn.hidden = false;
    btn.addEventListener("click", () => {
      Studio.desktopApi().choose_folder().then((p) => { if (p) ab.folder.value = p; });
    });
  });
  $("#abSave").addEventListener("click", async () => { paintAuto(await api("PUT", "/api/backup/auto", autoBody())); toast("Backup settings saved"); });
  $("#abRun").addEventListener("click", async (e) => {
    e.target.disabled = true; $("#abStatus").textContent = "Backing up…";
    try { paintAuto(await api("PUT", "/api/backup/auto", autoBody())); paintAuto(await api("POST", "/api/backup/auto/run")); toast("Backup created"); }
    catch (_) { paintAuto(await api("GET", "/api/backup/auto")); }
    finally { e.target.disabled = false; }
  });
  $("#abFiles").addEventListener("click", async (e) => {
    const li = e.target.closest("[data-name]");
    if (!li || !e.target.closest("[data-del]")) return;
    if (!(await askConfirm({ title: "Delete this backup?", message: li.dataset.name, confirmLabel: "Delete backup" }))) return;
    paintAuto(await api("DELETE", `/api/backup/auto/${li.dataset.name}`));
  });
  api("GET", "/api/backup/auto").then(paintAuto);

  const trashEl = $("#trashList");
  async function loadTrash() {
    const items = await api("GET", "/api/trash");
    trashEl.innerHTML = items.length ? items.map((t) => `<li data-id="${t.id}"><span class="grow"><b>${esc(t.label)}</b> <span class="tagchip">${esc(t.kind)}</span>
        <span class="muted">· deleted ${esc(new Date(t.created_at.replace(" ", "T") + "Z").toLocaleString([], { dateStyle: "medium", timeStyle: "short" }))}</span></span><button class="btn sm" data-restore>Restore</button><button class="btn sm ghost" data-discard>Delete for good</button></li>`).join("")
      : `<li class="muted">Nothing deleted recently.</li>`;
  }
  trashEl.addEventListener("click", async (e) => {
    const li = e.target.closest("[data-id]");
    if (!li) return;
    if (e.target.closest("[data-restore]")) {
      const r = await api("POST", `/api/undo/${li.dataset.id}`);
      toast(r.skipped ? `Restored (${r.skipped} part${r.skipped > 1 ? "s" : ""} couldn't be)` : `Restored “${r.label}”`);
      loadTrash();
    } else if (e.target.closest("[data-discard]")) {
      if (!(await askConfirm({ title: "Delete for good?", message: "This can't be undone.", confirmLabel: "Delete for good" }))) return;
      await api("DELETE", `/api/trash/${li.dataset.id}`);
      loadTrash();
    }
  });
  loadTrash();

  /* ---------------- backup / restore ---------------- */
  const restoreInput = $("#restoreFile");
  const restoreName = $("#restoreFileName");
  $("#pickRestore").addEventListener("click", () => restoreInput.click());
  restoreInput.addEventListener("change", () => {
    const f = restoreInput.files[0];
    restoreName.textContent = f ? f.name : "No file chosen";
    restoreName.classList.toggle("has-file", !!f);
  });
  $("#restoreBtn").addEventListener("click", async () => {
    const f = restoreInput.files[0];
    if (!f) return toast("Choose a backup zip first", true);
    const ok = await askConfirm({
      title: "Restore this backup?",
      message: "Your current database and uploads will be replaced. A safety copy is saved under instance/backups/ first. Any playing audio will be stopped first.",
      confirmLabel: "Restore",
    });
    if (!ok) return;
    if (typeof Studio.stopAudio === "function") Studio.stopAudio();
    const fd = new FormData();
    fd.append("file", f);
    $("#restoreBtn").disabled = true;
    try {
      const r = await api("POST", "/api/backup/restore", fd);
      $("#restoreResult").textContent =
        `Restored — ${r.files} media files. Safety copy: ${r.safety_db}. Reload the page.`;
      toast("Restore complete");
      setTimeout(() => location.reload(), 900);
    } finally {
      $("#restoreBtn").disabled = false;
    }
  });
})();
