/* Audio panel for the track editor:
   - several audio versions per track (desktop drop/browse links the original; browser copies)
   - waveform: click to seek, drag to set a loop region
   - timestamped comments with markers on the waveform
   - A/B compare two versions in sync, optionally loudness-matched
   - waveform + loudness (BS.1770-4 LUFS, sample peak) are analysed in the browser and cached on the server
*/
(() => {
  const { esc, api, toast, askConfirm, fmtClock, timeAgo } = Studio;

  const I = {
    play: '<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>',
    pause: '<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>',
    start: '<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><rect x="5" y="5" width="3" height="14" rx="1"/><path d="M20 5v14L9 12z"/></svg>',
    loop: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 2l4 4-4 4"/><path d="M3 11V9a3 3 0 0 1 3-3h15"/><path d="M7 22l-4-4 4-4"/><path d="M21 13v2a3 3 0 0 1-3 3H3"/></svg>',
    x: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>',
    dl: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v12M6 12l6 6 6-6M4 20h16"/></svg>',
    plus: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>',
    flag: '<svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor"><path d="M5 3v18h2v-7h11l-2-4 2-4H7V3z"/></svg>',
  };

  const AUDIO_RE = /\.(mp3|wav|m4a|aac|ogg|flac|aiff?|webm)$/i;
  const MAX_BYTES = 250 * 1024 * 1024;
  const fmtSize = (b) => (b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);
  const fmtDb = (v) => (v == null ? "–" : (v > 0 ? "+" : "") + v.toFixed(1));

  /* ------------------------------------------------------------------ analysis */
  /* Decode, build a waveform and measure BS.1770-4 integrated loudness (see loudness.js). */
  async function analyse(arrayBuffer) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) throw new Error("No Web Audio");
    const ctx = new AC();
    let audio;
    try { audio = await ctx.decodeAudioData(arrayBuffer.slice(0)); } finally { ctx.close(); }

    const n = audio.length, sr = audio.sampleRate;
    const BINS = 800;
    const binSize = Math.max(1, Math.floor(n / BINS));
    const peaks = new Float32Array(BINS);
    let samplePeak = 0;
    const channels = [];
    for (let c = 0; c < audio.numberOfChannels; c++) {
      const d = audio.getChannelData(c);
      channels.push(d);
      for (let b = 0; b < BINS; b++) {
        const from = b * binSize, to = b === BINS - 1 ? n : from + binSize;
        let m = peaks[b];
        for (let i = from; i < to; i++) { const a = d[i] < 0 ? -d[i] : d[i]; if (a > m) m = a; }
        peaks[b] = m;
        if (m > samplePeak) samplePeak = m;
      }
    }
    const norm = samplePeak > 0 ? samplePeak : 1;
    const out = {
      duration: audio.duration, peaks: Array.from(peaks, (p) => p / norm), lufs: null,
      peak_db: samplePeak > 0 ? Math.round(20 * Math.log10(samplePeak) * 10) / 10 : -120,
      analysis_ver: Loudness.VERSION,
    };
    try {
      const m = await Loudness.measure(channels, sr);
      if (m.lufs != null) out.lufs = Math.round(m.lufs * 10) / 10;
      if (m.shortTermMax != null) out.short_term_max = Math.round(m.shortTermMax * 10) / 10;
      if (m.lra != null) out.lra = Math.round(m.lra * 10) / 10;
    } catch (_) { /* waveform still works */ }
    return out;
  }

  // analyse one file at a time so a big album import doesn't exhaust memory
  let analysisChain = Promise.resolve();
  const queueAnalysis = (fn) => (analysisChain = analysisChain.then(fn, fn));

  /* ------------------------------------------------------------------ panel */
  function audioPanel(root, track, opts = {}) {
    const onChange = opts.onChange || (() => {});
    let versions = track.versions.map((v) => ({ ...v }));
    let comments = track.comments.map((c) => ({ ...c }));
    let slotA = versions.length ? versions[versions.length - 1].id : null;
    let slotB = null;
    let cur = "A";
    let matchLoud = true;
    let statsMore = false;
    let compareState = { key: "", summary: "", pending: false };
    let loop = { start: null, end: null, on: false };
    let sel = null;                       // live drag selection {a, b} in seconds
    let hoverX = null;
    let cmLock = null;                    // time captured when the comment box was focused
    let raf = 0;
    let playing = false;
    let destroyed = false;
    const els = new Map();                // version id -> Audio
    const analysing = new Set();
    const failed = new Set();

    root.innerHTML = `
      <div class="ap-drop" id="apDrop">
        <input type="file" id="apFile" accept="audio/*,.mp3,.wav,.m4a,.ogg,.flac,.aiff,.aif" multiple hidden>
        <span class="ap-drop-msg"></span>
      </div>
      <div id="apMain" hidden>
        <div class="ap-ab" id="apAB" hidden></div>
        <div class="ap-wave" id="apWave">
          <canvas id="apCanvas"></canvas>
          <div class="ap-markers" id="apMarkers"></div>
          <div class="ap-tip" id="apTip" hidden></div>
          <div class="ap-busy" id="apBusy" hidden></div>
        </div>
        <div class="ap-transport">
          <button type="button" class="ap-btn" id="apStart" title="Back to start">${I.start}</button>
          <button type="button" class="ap-play" id="apPlay" title="Play / pause (Space)">${I.play}</button>
          <span class="ap-time mono"><span id="apCur">0:00</span> / <span id="apDur">0:00</span></span>
          <span class="grow"></span>
          <button type="button" class="btn sm primary ap-ask" id="apAsk" title="Open Producer chat with this track and the version you’re viewing">Ask</button>
          <button type="button" class="ap-chip" id="apLoop" title="Loop the selected region (drag on the waveform to select)">${I.loop}<span>Loop</span></button>
          <button type="button" class="ap-chip" id="apLoopClear" title="Clear loop region" hidden>${I.x}</button>
        </div>
        <div class="ap-stats" id="apStats"></div>
        <div class="ap-spec" id="apSpec" hidden>
          <div class="ap-spec-head">
            <span>Spectrum</span>
            <span class="ap-spec-legend" id="apSpecLegend"></span>
          </div>
          <canvas id="apSpecCanvas" aria-label="Spectrum"></canvas>
          <p class="ap-spec-note muted" id="apSpecNote"></p>
        </div>

        <div class="tm-label tm-label-row"><span>Comments</span><span class="cl-count" id="apCmCount"></span></div>
        <div class="cl ap-cm-box">
          <div id="apComments"></div>
          <div class="cl-row cl-new ap-cm-new">
            <button type="button" class="cl-plus" id="apCmAdd" title="Add comment" aria-label="Add comment">${I.plus}</button>
            <input class="cl-text" id="apCmText" placeholder="Comment at 0:00 — press Enter" autocomplete="off">
          </div>
        </div>

        <div class="tm-label tm-label-row" style="margin-top:1.1rem"><span>Versions</span><span class="cl-count" id="apVerCount"></span></div>
        <div class="ap-versions" id="apVersions"></div>
      </div>`;

    const $ = (s) => root.querySelector(s);
    const drop = $("#apDrop"), fileIn = $("#apFile"), main = $("#apMain");
    const canvas = $("#apCanvas"), g2 = canvas.getContext("2d");
    const waveEl = $("#apWave"), tip = $("#apTip"), busy = $("#apBusy"), markersEl = $("#apMarkers");
    const playBtn = $("#apPlay"), curEl = $("#apCur"), durEl = $("#apDur");
    const loopBtn = $("#apLoop"), loopClear = $("#apLoopClear");
    const cmText = $("#apCmText");
    const css = getComputedStyle(root);
    const colour = (v, fb) => css.getPropertyValue(v).trim() || fb;

    /* ---------- helpers ---------- */
    const byId = (id) => versions.find((v) => v.id === id);
    const viewId = () => (cur === "B" && slotB ? slotB : slotA);
    const view = () => byId(viewId());
    const elOf = (id) => {
      if (!id) return null;
      let a = els.get(id);
      if (!a) {
        a = new Audio(byId(id).url);
        a.preload = "auto";
        a.addEventListener("loadedmetadata", () => { if (id === viewId()) paintTime(); });
        a.addEventListener("ended", () => { if (id === viewId()) { halt(); seek(0); } });
        els.set(id, a);
      }
      return a;
    };
    const activeIds = () => [slotA, slotB].filter(Boolean);
    const mainEl = () => elOf(viewId());
    const duration = () => {
      const v = view();
      const e = mainEl();
      return (v && v.duration) || (e && isFinite(e.duration) ? e.duration : 0);
    };
    const now = () => { const e = mainEl(); return e ? e.currentTime : 0; };

    function applyMix() {
      const vid = viewId();
      const A = byId(slotA), B = slotB ? byId(slotB) : null;
      let ga = 1, gb = 1;
      if (matchLoud && A && B && A.lufs != null && B.lufs != null) {
        const lo = Math.min(A.lufs, B.lufs);
        ga = Math.min(1, 10 ** ((lo - A.lufs) / 20));
        gb = Math.min(1, 10 ** ((lo - B.lufs) / 20));
      }
      for (const id of activeIds()) {
        const e = elOf(id);
        e.muted = id !== vid;
        e.volume = id === slotA ? ga : gb;
      }
    }

    function seek(t) {
      const d = duration();
      t = Math.max(0, d ? Math.min(t, d) : t);
      for (const id of activeIds()) elOf(id).currentTime = t;
      paintTime();
      draw();
    }

    async function play() {
      if (!viewId()) return;
      applyMix();
      const t = now();
      try {
        await Promise.all(activeIds().map((id) => { const e = elOf(id); e.currentTime = t; return e.play(); }));
      } catch (_) { toast("Couldn't play that file", true); halt(); return; }
      playing = true;
      playBtn.innerHTML = I.pause;
      playBtn.classList.add("on");
      tick();
    }
    function halt() {
      playing = false;
      cancelAnimationFrame(raf);
      for (const e of els.values()) e.pause();
      playBtn.innerHTML = I.play;
      playBtn.classList.remove("on");
      paintTime();
      draw();
    }
    const toggle = () => (playing ? halt() : play());

    function tick() {
      cancelAnimationFrame(raf);
      if (!playing || destroyed) return;
      const e = mainEl();
      if (loop.on && loop.start != null && e && e.currentTime >= loop.end) seek(loop.start);
      // keep the muted twin locked to the audible one
      const t = now();
      for (const id of activeIds()) {
        if (id === viewId()) continue;
        const o = elOf(id);
        if (Math.abs(o.currentTime - t) > 0.08) o.currentTime = t;
      }
      paintTime();
      draw();
      raf = requestAnimationFrame(tick);
    }

    function paintTime() {
      curEl.textContent = fmtClock(now());
      durEl.textContent = fmtClock(duration());
      if (cmLock == null) cmText.placeholder = `Comment at ${fmtClock(now())} — press Enter`;
    }

    /* ---------- waveform ---------- */
    function draw() {
      const W = canvas.clientWidth, H = canvas.clientHeight;
      if (!W || !H) return;
      const dpr = window.devicePixelRatio || 1;
      if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) {
        canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
      }
      g2.setTransform(dpr, 0, 0, dpr, 0, 0);
      g2.clearRect(0, 0, W, H);
      const v = view();
      const dur = duration() || 1;
      const prog = Math.min(1, now() / dur);
      const accent = colour("--accent", "#c8402f"), muted = colour("--muted", "#888");
      const xOf = (t) => (t / dur) * W;

      // loop region (or the one being dragged)
      const reg = sel ? { start: Math.min(sel.a, sel.b), end: Math.max(sel.a, sel.b), on: true } : loop;
      if (reg.start != null && reg.end != null) {
        g2.globalAlpha = reg.on ? 0.22 : 0.1;
        g2.fillStyle = accent;
        g2.fillRect(xOf(reg.start), 0, Math.max(2, xOf(reg.end) - xOf(reg.start)), H);
        g2.globalAlpha = reg.on ? 0.9 : 0.4;
        g2.fillRect(xOf(reg.start), 0, 2, H);
        g2.fillRect(xOf(reg.end) - 2, 0, 2, H);
        g2.globalAlpha = 1;
      }

      const peaks = v && v.peaks && v.peaks.length ? v.peaks : null;
      const mid = H / 2;
      if (peaks) {
        const bw = W / peaks.length;
        for (let i = 0; i < peaks.length; i++) {
          const x = i * bw;
          const h = Math.max(2, peaks[i] * (H - 10));
          g2.fillStyle = (x + bw / 2) / W <= prog ? accent : muted;
          g2.globalAlpha = (x + bw / 2) / W <= prog ? 1 : 0.55;
          g2.fillRect(x, mid - h / 2, Math.max(1, bw - 1), h);
        }
        g2.globalAlpha = 1;
      } else {
        g2.fillStyle = muted; g2.globalAlpha = 0.4;
        g2.fillRect(0, mid - 1, W, 2);
        g2.fillStyle = accent; g2.globalAlpha = 1;
        g2.fillRect(0, mid - 1, W * prog, 2);
      }
      // playhead
      g2.fillStyle = colour("--text", "#fff");
      g2.fillRect(Math.round(W * prog) - 1, 0, 2, H);
      // hover line
      if (hoverX != null) { g2.globalAlpha = 0.35; g2.fillRect(hoverX, 0, 1, H); g2.globalAlpha = 1; }
    }

    function paintMarkers() {
      const d = duration();
      const vid = viewId();
      markersEl.innerHTML = d ? comments.filter((c) => c.audio_id === vid).map((c) => `
        <button type="button" class="ap-flag ${c.done ? "done" : ""}" data-t="${c.at_seconds}" style="left:${Math.min(100, (c.at_seconds / d) * 100)}%"
          title="${esc(fmtClock(c.at_seconds))} — ${esc(c.text)}">${I.flag}</button>`).join("") : "";
    }

    const xToTime = (clientX) => {
      const r = canvas.getBoundingClientRect();
      return Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * duration();
    };
    let dragging = null;
    waveEl.addEventListener("mousedown", (e) => {
      if (e.button !== 0 || e.target.closest(".ap-flag")) return;
      dragging = { x0: e.clientX, t0: xToTime(e.clientX), moved: false };
      e.preventDefault();
    });
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    function onMove(e) {
      const r = canvas.getBoundingClientRect();
      if (dragging) {
        if (!dragging.moved && Math.abs(e.clientX - dragging.x0) > 4) dragging.moved = true;
        if (dragging.moved) { sel = { a: dragging.t0, b: xToTime(e.clientX) }; draw(); }
      }
      const inside = e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
      if (inside || dragging) {
        hoverX = Math.max(0, Math.min(r.width, e.clientX - r.left));
        tip.hidden = false;
        tip.textContent = fmtClock(xToTime(e.clientX));
        tip.style.left = `${hoverX}px`;
      } else { hoverX = null; tip.hidden = true; }
      if (!playing) draw();
    }
    function onUp(e) {
      if (!dragging) return;
      const d = dragging; dragging = null;
      if (d.moved && sel) {
        const s = Math.min(sel.a, sel.b), en = Math.max(sel.a, sel.b);
        sel = null;
        if (en - s > 0.25) { loop = { start: s, end: en, on: true }; paintLoop(); if (now() < s || now() > en) seek(s); }
      } else seek(xToTime(e.clientX));
      draw();
    }
    waveEl.addEventListener("mouseleave", () => { hoverX = null; tip.hidden = true; if (!playing) draw(); });
    markersEl.addEventListener("click", (e) => {
      const f = e.target.closest(".ap-flag");
      if (f) { seek(+f.dataset.t); }
    });

    function paintLoop() {
      const has = loop.start != null;
      loopBtn.classList.toggle("on", has && loop.on);
      loopClear.hidden = !has;
      loopBtn.title = has ? `Loop ${fmtClock(loop.start)}–${fmtClock(loop.end)} (click to switch on/off)` : "Drag on the waveform to select a region to loop";
      draw();
    }
    loopBtn.addEventListener("click", () => {
      if (loop.start == null) return toast("Drag across the waveform to choose a region to loop");
      loop.on = !loop.on; paintLoop();
    });
    loopClear.addEventListener("click", () => { loop = { start: null, end: null, on: false }; paintLoop(); });
    $("#apAsk")?.addEventListener("click", () => {
      halt();
      const q = new URLSearchParams({ track: String(track.id) });
      if (slotB && slotA) {
        q.set("version", String(slotA));
        q.set("compare", String(slotB));
      } else {
        const vid = viewId();
        if (vid) q.set("version", String(vid));
      }
      location.href = `/chat?${q}`;
    });

    new ResizeObserver(() => draw()).observe(waveEl);
    const specCanvas = $("#apSpecCanvas");
    if (specCanvas) new ResizeObserver(() => paintSpectrum()).observe(specCanvas);

    /* ---------- transport ---------- */
    playBtn.addEventListener("click", toggle);
    $("#apStart").addEventListener("click", () => seek(loop.on && loop.start != null ? loop.start : 0));
    const onKey = (e) => {
      if (destroyed || root.hidden || !root.offsetParent) return;
      const tag = e.target.tagName;
      if (/INPUT|TEXTAREA|SELECT|BUTTON/.test(tag) || e.target.isContentEditable) return;
      if (e.key === " ") { e.preventDefault(); toggle(); }
      else if ((e.key === "a" || e.key === "A") && slotB) switchTo("A");
      else if ((e.key === "b" || e.key === "B") && slotB) switchTo("B");
    };
    document.addEventListener("keydown", onKey);

    /* ---------- A/B ---------- */
    function switchTo(which) {
      if (which === cur || (which === "B" && !slotB)) return;
      const t = now();
      cur = which;
      applyMix();
      for (const id of activeIds()) elOf(id).currentTime = t;   // twin continues from the same moment
      paintAB(); paintVersions(); paintStats(); paintComments(); paintMarkers(); paintTime(); draw();
    }

    function paintAB() {
      const box = $("#apAB");
      if (!slotB) { box.hidden = true; return; }
      const A = byId(slotA), B = byId(slotB);
      let note = "";
      if (A.lufs != null && B.lufs != null) {
        const diff = B.lufs - A.lufs;
        note = Math.abs(diff) < 0.15 ? "Same loudness"
          : `${diff > 0 ? "B" : "A"} is ${Math.abs(diff).toFixed(1)} LU louder`;
      }
      box.hidden = false;
      box.innerHTML = `
        <div class="seg ap-seg">
          <button type="button" data-ab="A" class="${cur === "A" ? "active" : ""}"><b>A</b> ${esc(A.label)}</button>
          <button type="button" data-ab="B" class="${cur === "B" ? "active" : ""}"><b>B</b> ${esc(B.label)}</button>
        </div>
        <label class="ap-match" title="Turns the louder version down so the comparison isn't biased by volume"><input type="checkbox" id="apMatch" ${matchLoud ? "checked" : ""}> Match loudness</label>
        <span class="muted ap-ab-note">${esc(note)}</span>
        <button type="button" class="icon-btn" data-ab-off title="Stop comparing">${I.x}</button>`;
    }
    $("#apAB").addEventListener("click", (e) => {
      const b = e.target.closest("[data-ab]");
      if (b) return switchTo(b.dataset.ab);
      if (e.target.closest("[data-ab-off]")) setB(null);
    });
    $("#apAB").addEventListener("change", (e) => { if (e.target.id === "apMatch") { matchLoud = e.target.checked; applyMix(); } });

    function setB(id) {
      const wasPlaying = playing, t = now();
      halt();
      slotB = id; cur = "A";
      if (id) statsMore = true;
      for (const [vid, e] of els) if (!activeIds().includes(vid)) { e.pause(); }
      refreshAll();
      seek(t);
      if (wasPlaying) play();
    }
    function setA(id) {
      const wasPlaying = playing, t = now();
      halt();
      slotA = id; if (slotB === id) slotB = null; cur = "A";
      refreshAll();
      seek(t);
      if (wasPlaying) play();
    }

    /* ---------- stats ---------- */
    function paintStats() {
      const v = view();
      const box = $("#apStats");
      if (!v) { box.innerHTML = ""; return; }
      if (failed.has(v.id) && !v.analysed) {
        box.innerHTML = `<span class="muted">Waveform and loudness aren't available for this file type in your browser, but it will still play.</span>`;
        paintSpectrum();
        return;
      }
      const loudPending = analysing.has(v.id) || (v.lufs == null && !v.analysed && !failed.has(v.id));
      const bounceBits = [];
      if (v.short_term_max != null) bounceBits.push(`<span class="ap-stat" title="Loudest 3-second short-term loudness. Useful for the hottest passage, not the whole-song average."><i>Short-term</i><b>${Number(v.short_term_max).toFixed(1)}</b><em>LUFS</em></span>`);
      if (v.lra != null) bounceBits.push(`<span class="ap-stat" title="Loudness range (EBU Tech 3342). Higher means more variation between quiet and loud passages."><i>LRA</i><b>${Number(v.lra).toFixed(1)}</b><em>LU</em></span>`);
      let bandsHtml = "";
      let bounceNote = "";
      if (v.bounce_status === "ready") {
        if (v.stereo_width != null) bounceBits.push(`<span class="ap-stat" title="Stereo width from mid/side energy. 0% is mono; higher is wider."><i>Width</i><b>${Math.round(v.stereo_width * 100)}</b><em>%</em></span>`);
        if (v.stereo_corr != null) bounceBits.push(`<span class="ap-stat" title="Left/right correlation. Near +1 is mono-safe; near 0 or negative often collapses or sounds odd in mono."><i>Corr</i><b>${Number(v.stereo_corr).toFixed(2)}</b></span>`);
        if (v.clip_count != null) bounceBits.push(`<span class="ap-stat" title="Samples at or near 0 dBFS on the original file. 0 is clean."><i>Clips</i><b>${Number(v.clip_count)}</b></span>`);
        const sp = v.spectral || {};
        if (sp.low != null) bounceBits.push(`<span class="ap-stat" title="Share of energy below 250 Hz / 250 Hz–4 kHz / above 4 kHz."><i>Low/Mid/High</i><b>${Math.round(sp.low)}/${Math.round(sp.mid)}/${Math.round(sp.high)}</b><em>%</em></span>`);
        if (v.est_bpm != null) bounceBits.push(`<span class="ap-stat" title="BPM estimated from this bounce. Track BPM is filled only if it was empty."><i>Est. BPM</i><b>${Math.round(v.est_bpm)}</b></span>`);
        if (v.est_key) bounceBits.push(`<span class="ap-stat" title="Key estimated from this bounce. Track key is filled only if it was empty."><i>Est. key</i><b>${esc(v.est_key)}</b></span>`);
        const bd = v.bands || {};
        const bandKeys = [["sub","Sub"],["bass","Bass"],["low_mid","Lo-mid"],["mid","Mid"],["presence","Pres"],["high","High"],["air","Air"]];
        if (bd.sub != null) {
          const tip = "7-band energy share: sub under 60 Hz, bass 60–250, low-mid 250–500, mid 500–2k, presence 2–4k, high 4–8k, air 8k+.";
          bandsHtml = `<div class="ap-stats-line ap-bands" title="${tip}">${bandKeys.map(([k, lab]) =>
            `<span><i>${lab}</i><b>${Math.round(bd[k] || 0)}</b></span>`).join("")}</div>`;
        }
        const sections = Array.isArray(v.sections) ? v.sections : [];
        if (sections.length) {
          bandsHtml += `<div class="ap-sections" title="Timed slices from Analyse bounce. Level is relative to the loudest section, not LUFS. Click a row to seek.">
            <div class="ap-sections-head"><span>Sections</span><span>Level</span><span>Width</span><span>Sub/Bass/Mid/High</span></div>
            ${sections.map((s) => {
              const bands = s.bands || {};
              const tone = [bands.sub, bands.bass, bands.mid, bands.high].every((n) => n != null)
                ? `${Math.round(bands.sub || 0)}/${Math.round(bands.bass || 0)}/${Math.round(bands.mid || 0)}/${Math.round((bands.high || 0) + (bands.air || 0))}`
                : "–";
              const level = Number(s.level_db);
              const levelTxt = Number.isFinite(level) ? `${level.toFixed(1)} dB` : "–";
              const width = s.stereo_width != null ? `${Math.round(Number(s.stereo_width) * 100)}%` : "–";
              return `<button type="button" class="ap-section" data-seek="${Number(s.start) || 0}">
                <span class="mono">${esc(fmtClock(s.start))}–${esc(fmtClock(s.end))}</span>
                <span>${esc(levelTxt)}</span>
                <span>${esc(width)}</span>
                <span class="mono">${esc(tone)}</span>
              </button>`;
            }).join("")}
          </div>`;
        } else {
          bandsHtml += `<p class="muted ap-sections-note">Re-analyse this bounce to measure timed sections.</p>`;
        }
      } else if (v.bounce_status === "pending") {
        const pct = Number(v.bounce_pct) || 0;
        const label = v.bounce_progress || "Analysing bounce…";
        bounceNote = `<span class="muted" title="Analyse bounce is running on the full file.">${esc(label)}${pct ? ` · ${pct}%` : ""}</span>`;
      } else if (v.bounce_status === "error") {
        bounceNote = `<span class="muted" title="${esc(v.bounce_error || "error")}">Bounce analyse failed: ${esc(v.bounce_error || "error")}</span>`;
      }
      const hasMore = bounceBits.length > 0 || !!bandsHtml || !!(slotB && (AorBLoud(slotA, slotB) || byId(slotB)?.bounce_status === "ready" || v.bounce_status === "ready"));
      // Don't hide bounce stats while browser loudness is still chewing a large WAV
      const loudTip = loudPending
        ? "Large WAVs can take a few minutes to measure loudness in the browser."
        : "Integrated loudness, ITU-R BS.1770-4. Streaming targets are around -14 LUFS.";
      const loudBlock = loudPending
        ? `<span class="muted" title="${esc(loudTip)}">Analysing loudness…</span>`
        : `<span class="ap-stat" title="${esc(loudTip)}"><i>Loudness</i><b>${v.lufs == null ? "–" : v.lufs.toFixed(1)}</b><em>LUFS</em></span>
        <span class="ap-stat" title="Sample peak (not true peak), in dBFS."><i>Peak</i><b>${fmtDb(v.peak_db)}</b><em>dBFS</em></span>
        ${v.lufs != null && v.peak_db != null ? `<span class="ap-stat" title="Crest / PLR: sample peak minus integrated LUFS. Loud masters often sit around 6–10 dB; quieter mixdowns are often higher."><i>PLR</i><b>${(v.peak_db - v.lufs).toFixed(1)}</b><em>dB</em></span>` : ""}
        <span class="ap-stat" title="Duration of this audio version."><i>Length</i><b>${fmtClock(v.duration)}</b></span>`;
      const moreBtn = hasMore
        ? `<button type="button" class="btn ghost sm ap-more" data-more aria-expanded="${statsMore ? "true" : "false"}">${statsMore ? "Less" : "More"}</button>`
        : "";
      box.innerHTML = `
        <div class="ap-stats-line ap-stats-main">${loudBlock}${bounceNote}${moreBtn}</div>
        ${statsMore && bounceBits.length ? `<div class="ap-stats-line">${bounceBits.join("")}</div>` : ""}
        ${statsMore ? bandsHtml : ""}
        ${statsMore && slotB ? `<p class="muted ap-compare" title="Measured B minus A. Loudness-matched peak is shown when the two versions differ in loudness. Louder or wider is a change, not a verdict.">${esc(compareLine())}</p>` : ""}`;
      paintSpectrum();
      if (statsMore && slotB) ensureCompare();
    }

    function compareKey() {
      if (!slotB || !slotA) return "";
      const A = byId(slotA), B = byId(slotB);
      return [slotA, slotB, A?.bounce_status || "", B?.bounce_status || "", A?.lufs ?? "", B?.lufs ?? "", A?.lra ?? "", B?.lra ?? "", A?.bounce_analysed_at || "", B?.bounce_analysed_at || ""].join(":");
    }

    function AorBLoud(aId, bId) {
      const A = byId(aId), B = byId(bId);
      return A?.lufs != null && B?.lufs != null;
    }

    function compareLine() {
      const key = compareKey();
      if (!key) return "";
      if (compareState.key === key && compareState.summary) return compareState.summary;
      const A = byId(slotA), B = byId(slotB);
      if (!AorBLoud(slotA, slotB) && (A?.bounce_status !== "ready" || B?.bounce_status !== "ready")) {
        return "Measure loudness on both versions to compare them.";
      }
      return compareState.pending ? "Comparing measurements…" : "Comparing measurements…";
    }

    async function ensureCompare() {
      const key = compareKey();
      if (!key) return;
      const A = byId(slotA), B = byId(slotB);
      if (!AorBLoud(slotA, slotB) && (A?.bounce_status !== "ready" || B?.bounce_status !== "ready")) {
        compareState = { key, summary: "Measure loudness on both versions to compare them.", pending: false };
        return;
      }
      if (compareState.key === key && (compareState.summary || compareState.pending)) return;
      compareState = { key, summary: "", pending: true };
      try {
        const data = await api("GET", `/api/versions/compare?a=${slotA}&b=${slotB}`);
        if (compareKey() !== key) return;
        compareState = { key, summary: data.summary || "B − A: measurements are close.", pending: false };
      } catch (_) {
        if (compareKey() !== key) return;
        compareState = { key, summary: "Could not compare these versions.", pending: false };
      }
      if (!destroyed) paintStats();
    }
    $("#apStats").addEventListener("click", (e) => {
      const sec = e.target.closest("[data-seek]");
      if (sec && sec.classList.contains("ap-section")) {
        seek(Number(sec.dataset.seek) || 0);
        return;
      }
      if (!e.target.closest("[data-more]")) return;
      statsMore = !statsMore;
      paintStats();
      if (statsMore) requestAnimationFrame(() => paintSpectrum());
    });

    const SPEC_BANDS = [["sub","Sub"],["bass","Bass"],["low_mid","Lo-mid"],["mid","Mid"],["presence","Pres"],["high","High"],["air","Air"]];
    const hasCurve = (v) => Array.isArray(v?.curve?.db) && v.curve.db.length >= 8;
    const hasBands = (v) => v?.bands && v.bands.sub != null;
    const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

    function fitSpecCanvas(canvas) {
      const dpr = window.devicePixelRatio || 1;
      const w = Math.max(1, canvas.clientWidth);
      const h = Math.max(1, canvas.clientHeight);
      const tw = Math.round(w * dpr), th = Math.round(h * dpr);
      if (canvas.width !== tw || canvas.height !== th) { canvas.width = tw; canvas.height = th; }
      const ctx = canvas.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return { ctx, w, h };
    }

    function drawSpecGrid(ctx, w, h, pad, ticks) {
      const border = cssVar("--border"), text = cssVar("--muted");
      ctx.clearRect(0, 0, w, h);
      ctx.strokeStyle = border;
      ctx.lineWidth = 1;
      const plotW = w - pad.l - pad.r, plotH = h - pad.t - pad.b;
      for (const tick of ticks) {
        const y = pad.t + tick.t * plotH;
        ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(pad.l + plotW, y); ctx.stroke();
        ctx.fillStyle = text; ctx.font = "10px ui-monospace, monospace";
        ctx.fillText(tick.label, 4, y + 3);
      }
      return { plotW, plotH };
    }

    function drawCurve(ctx, curve, color, pad, plotW, plotH, fill) {
      const db = curve.db.map(Number);
      const n = db.length;
      const xAt = (i) => pad.l + (n === 1 ? 0 : (i / (n - 1)) * plotW);
      const yAt = (v) => pad.t + ((0 - Math.max(-48, Math.min(0, v))) / 48) * plotH;
      ctx.beginPath();
      db.forEach((v, i) => { const x = xAt(i), y = yAt(v); if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y); });
      if (fill) {
        ctx.lineTo(xAt(n - 1), pad.t + plotH);
        ctx.lineTo(xAt(0), pad.t + plotH);
        ctx.closePath();
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.beginPath();
        db.forEach((v, i) => { const x = xAt(i), y = yAt(v); if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y); });
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.8;
      ctx.stroke();
    }

    function drawBandBars(ctx, series, pad, plotW, plotH) {
      const n = SPEC_BANDS.length;
      const groupW = plotW / n;
      const barW = Math.min(14, groupW * (series.length > 1 ? 0.28 : 0.42));
      series.forEach((s, si) => {
        ctx.fillStyle = s.color;
        SPEC_BANDS.forEach(([k], i) => {
          const share = Math.max(0, Number(s.bands[k]) || 0);
          const h = (share / 100) * plotH;
          const cx = pad.l + i * groupW + groupW / 2;
          const x = series.length > 1 ? cx + (si === 0 ? -barW - 1 : 1) : cx - barW / 2;
          ctx.fillRect(x, pad.t + plotH - h, barW, h);
        });
      });
    }

    function paintSpectrum() {
      const box = $("#apSpec"), canvas = $("#apSpecCanvas");
      const legend = $("#apSpecLegend"), note = $("#apSpecNote");
      if (!box || !canvas) return;
      if (!statsMore) { box.hidden = true; return; }
      const A = byId(slotA);
      const B = slotB ? byId(slotB) : null;
      const comparing = !!B;
      const useCurves = comparing ? (hasCurve(A) && hasCurve(B)) : hasCurve(A);
      const useBands = !useCurves && (comparing ? (hasBands(A) && hasBands(B)) : hasBands(A));

      if (!useCurves && !useBands) {
        const need = comparing && ((A?.bounce_status === "ready") !== (B?.bounce_status === "ready"));
        if (need) {
          box.hidden = false;
          legend.innerHTML = "";
          note.textContent = "Analyse both versions to overlay their spectra.";
          const { ctx, w, h } = fitSpecCanvas(canvas);
          ctx.clearRect(0, 0, w, h);
        } else box.hidden = true;
        return;
      }

      box.hidden = false;
      const accent = cssVar("--accent"), warn = cssVar("--warn"), muted = cssVar("--muted");
      if (comparing) {
        legend.innerHTML = `<span class="a"><i></i>A ${esc(A.label)}</span><span class="b"><i></i>B ${esc(B.label)}</span>`;
      } else {
        legend.innerHTML = `<span class="a"><i></i>${esc(A.label)}</span>`;
      }

      const { ctx, w, h } = fitSpecCanvas(canvas);
      const pad = { l: 28, r: 8, t: 8, b: 18 };
      const ticks = useCurves
        ? [0, -12, -24, -36, -48].map((db) => ({ t: (0 - db) / 48, label: String(db) }))
        : [0, 25, 50, 75, 100].map((p) => ({ t: 1 - p / 100, label: `${p}` }));
      const { plotW, plotH } = drawSpecGrid(ctx, w, h, pad, ticks);

      if (useCurves) {
        if (comparing) {
          drawCurve(ctx, B.curve, warn, pad, plotW, plotH, null);
          drawCurve(ctx, A.curve, accent, pad, plotW, plotH, null);
        } else {
          const fill = cssVar("--accent-soft") || "transparent";
          drawCurve(ctx, A.curve, accent, pad, plotW, plotH, fill);
        }
        const fmin = Number(A.curve.fmin) || 30, fmax = Number(A.curve.fmax) || 16000;
        ctx.fillStyle = muted; ctx.font = "10px ui-monospace, monospace";
        for (const hz of [50, 100, 200, 500, 1000, 2000, 5000, 10000]) {
          if (hz < fmin || hz > fmax) continue;
          const x = pad.l + (Math.log(hz / fmin) / Math.log(fmax / fmin)) * plotW;
          const lab = hz >= 1000 ? `${hz / 1000}k` : String(hz);
          ctx.fillText(lab, x - 8, h - 4);
        }
        note.textContent = comparing
          ? "Each curve is scaled to its own peak, so this compares tone rather than loudness."
          : "Mean spectrum of this version, scaled to its peak.";
        if (comparing && (!hasCurve(A) || !hasCurve(B))) {
          note.textContent = "Re-analyse both versions for the finer spectrum overlay.";
        }
      } else {
        const series = comparing
          ? [{ bands: A.bands, color: accent }, { bands: B.bands, color: warn }]
          : [{ bands: A.bands, color: accent }];
        drawBandBars(ctx, series, pad, plotW, plotH);
        ctx.fillStyle = muted; ctx.font = "10px ui-monospace, monospace";
        SPEC_BANDS.forEach(([, lab], i) => {
          const x = pad.l + (i + 0.5) * (plotW / SPEC_BANDS.length);
          ctx.fillText(lab, x - 12, h - 4);
        });
        note.textContent = comparing
          ? "7-band share overlay. Re-analyse both versions for the finer spectrum curve."
          : "7-band energy share. Re-analyse this version for the finer spectrum curve.";
      }
    }

    /* ---------- comments ---------- */
    function paintComments() {
      const vid = viewId();
      const list = comments.filter((c) => c.audio_id === vid);
      $("#apCmCount").textContent = list.length ? `${list.filter((c) => !c.done).length} open · ${list.length}` : "";
      $("#apComments").innerHTML = list.map((c) => `
        <div class="cl-row ap-cm ${c.done ? "done" : ""}" data-id="${c.id}">
          <input class="cl-check" type="checkbox" data-done ${c.done ? "checked" : ""} aria-label="Fixed">
          <div class="ap-cm-main"><button type="button" class="ap-cm-time mono" data-seek="${c.at_seconds}">${fmtClock(c.at_seconds)}</button><span class="ap-cm-text">${esc(c.text)}</span></div>
          <button class="cl-x" type="button" data-del title="Delete comment" aria-label="Delete comment">${I.x}</button>
        </div>`).join("");
      paintMarkers();
    }
    $("#apComments").addEventListener("click", async (e) => {
      const row = e.target.closest(".ap-cm");
      if (!row) return;
      const id = +row.dataset.id;
      const sk = e.target.closest("[data-seek]");
      if (sk) return seek(+sk.dataset.seek);
      if (e.target.closest("[data-del]")) {
        await api("DELETE", `/api/comments/${id}`);
        comments = comments.filter((c) => c.id !== id);
        paintComments(); onChange();
      }
    });
    $("#apComments").addEventListener("change", async (e) => {
      if (!e.target.matches("[data-done]")) return;
      const id = +e.target.closest(".ap-cm").dataset.id;
      const c = await api("PUT", `/api/comments/${id}`, { done: e.target.checked });
      Object.assign(comments.find((x) => x.id === id), c);
      paintComments(); onChange();
    });
    cmText.addEventListener("focus", () => { if (cmLock == null) cmLock = now(); cmText.placeholder = `Comment at ${fmtClock(cmLock)}`; });
    cmText.addEventListener("input", () => { if (cmLock == null) cmLock = now(); });
    cmText.addEventListener("blur", () => { if (!cmText.value.trim()) { cmLock = null; paintTime(); } });
    async function addComment() {
      const text = cmText.value.trim();
      if (!text) { cmText.focus(); return; }
      const c = await api("POST", `/api/tracks/${track.id}/comments`, { text, audio_id: viewId(), at_seconds: cmLock ?? now() });
      comments.push(c);
      comments.sort((a, b) => a.at_seconds - b.at_seconds || a.id - b.id);
      cmText.value = ""; cmLock = null;
      paintComments(); paintTime(); onChange();
      cmText.focus();
    }
    $("#apCmAdd").addEventListener("click", addComment);
    cmText.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); addComment(); } });

    /* ---------- versions list ---------- */
    function paintVersions() {
      $("#apVerCount").textContent = versions.length > 1 ? `${versions.length} versions` : "";
      $("#apVersions").innerHTML = versions.map((v) => {
        const bounceHint = v.bounce_status === "ready"
          ? (v.stereo_width != null ? `width ${Math.round(v.stereo_width * 100)}%` : "bounce OK")
          : v.bounce_status === "pending"
            ? (v.bounce_pct ? `analysing ${v.bounce_pct}%` : (v.bounce_progress || "analysing…"))
          : v.bounce_status === "error" ? "analyse failed" : null;
        const meta = [
          v.lufs != null ? `${v.lufs.toFixed(1)} LUFS` : null,
          v.peak_db != null ? `peak ${fmtDb(v.peak_db)} dB` : null,
          bounceHint,
          v.duration ? fmtClock(v.duration) : null,
          fmtSize(v.size),
          v.missing ? "file missing" : null,
          v.changed ? "file changed" : null,
          v.linked && !v.frozen ? "linked" : null,
          v.frozen ? "frozen" : null,
          timeAgo((v.created_at || "").slice(0, 10) || new Date().toISOString().slice(0, 10)),
        ].filter(Boolean).join(" · ");
        const analyseLabel = v.bounce_status === "pending"
          ? (v.bounce_pct ? `${v.bounce_pct}%` : "…")
          : v.bounce_status === "ready" ? "Re-analyse" : "Analyse";
        const freezeTitle = v.can_unfreeze
          ? "Copied into the portal. Turn off to use the original file again."
          : v.can_freeze
            ? "Copy this bounce into the portal so later overwrites of the original do not change it."
            : v.linked
              ? "The original file is missing, so the portal copy stays."
              : "This version is already a copy in the portal.";
        const freezeOn = !!v.frozen;
        const freezeLock = !(v.can_freeze || v.can_unfreeze);
        const linkBtn = freezeLock && v.frozen && !v.linked && Studio.desktopApi()
          ? `<button type="button" class="btn sm ap-link" data-link title="Choose the original bounce so Freeze can be turned off">Link original</button>`
          : "";
        return `
        <div class="ap-ver ${v.id === slotA ? "is-a" : ""} ${v.id === slotB ? "is-b" : ""} ${v.missing ? "is-missing" : ""}" data-id="${v.id}">
          <div class="ap-slots">
            <button type="button" class="ap-slot ${v.id === slotA ? "on" : ""}" data-slot="A" title="Play this version">A</button>
            ${versions.length > 1 ? `<button type="button" class="ap-slot ${v.id === slotB ? "on" : ""}" data-slot="B" title="Compare this version against A">B</button>` : ""}
          </div>
          <div class="ap-ver-main">
            <input class="ap-ver-label" value="${esc(v.label)}" maxlength="60" aria-label="Version name">
            <div class="ap-ver-meta">${esc(meta)}</div>
          </div>
          ${linkBtn}
          <label class="ap-freeze" title="${esc(freezeTitle)}"><input type="checkbox" data-freeze ${freezeOn ? "checked" : ""} ${freezeLock ? "disabled" : ""}>Freeze</label>
          <button type="button" class="btn sm ap-analyse" data-analyse ${v.bounce_status === "pending" || v.missing ? "disabled" : ""} title="Spectrum, stereo width/correlation, clips, estimated BPM/key (optional librosa)">${analyseLabel}</button>
          <a class="icon-btn" href="${esc(v.url)}" download="${esc(v.original_name || v.label)}" title="Download">${I.dl}</a>
          <button type="button" class="icon-btn ap-ver-del" data-del title="Delete this version">${I.x}</button>
        </div>`;
      }).join("");
    }

    let bouncePoll = null;
    const stopBouncePoll = () => { if (bouncePoll) { clearInterval(bouncePoll); bouncePoll = null; } };
    const mergeVersion = (v) => {
      const cur = byId(v.id);
      if (cur) Object.assign(cur, v);
      else versions.push(v);
    };
    /** Push BPM/key into Details inputs when bounce filled empty track fields. */
    const syncDetailsBpmKey = (v) => {
      if (!v || v.bounce_status !== "ready") return;
      const bpmVal = v.track_bpm != null && v.track_bpm !== ""
        ? v.track_bpm
        : (v.est_bpm != null ? Math.round(Number(v.est_bpm)) : null);
      const keyVal = (v.track_musical_key || v.est_key || "").trim();
      if (bpmVal != null) track.bpm = bpmVal;
      if (keyVal) track.musical_key = keyVal;
      const scope = el.closest(".modal-back") || el.closest(".modal") || document;
      const bpmIn = scope.querySelector("[name=bpm]");
      const keyIn = scope.querySelector("[name=musical_key]");
      if (bpmIn && !String(bpmIn.value || "").trim() && bpmVal != null) bpmIn.value = bpmVal;
      if (keyIn && !String(keyIn.value || "").trim() && keyVal) keyIn.value = keyVal;
    };
    const pollBounce = () => {
      const pending = versions.filter((v) => v.bounce_status === "pending");
      if (!pending.length) { stopBouncePoll(); return; }
      if (bouncePoll) return;
      bouncePoll = setInterval(async () => {
        try {
          for (const p of versions.filter((v) => v.bounce_status === "pending")) {
            const again = await api("GET", `/api/versions/${p.id}?lite=1`);
            // lite responses omit waveform peaks — keep the ones we already have
            const prev = byId(p.id);
            const keepPeaks = prev?.peaks;
            const keepAnalysed = prev?.analysed;
            mergeVersion(again);
            const curV = byId(p.id);
            if (curV && keepPeaks && (!again.peaks || !again.peaks.length)) curV.peaks = keepPeaks;
            if (curV && keepAnalysed && !again.analysed) curV.analysed = true;
            syncDetailsBpmKey(again);
          }
          paintVersions();
          paintStats();
          onChange();
          if (!versions.some((v) => v.bounce_status === "pending")) stopBouncePoll();
        } catch (_) { /* keep polling — a locked DB or blip should not freeze the UI at 90% */ }
      }, 1500);
    };

    $("#apVersions").addEventListener("click", async (e) => {
      const row = e.target.closest(".ap-ver");
      if (!row) return;
      const id = +row.dataset.id;
      const slot = e.target.closest("[data-slot]");
      if (slot) {
        if (slot.dataset.slot === "A") setA(id);
        else if (id !== slotA) setB(slotB === id ? null : id);
        return;
      }
      if (e.target.closest("[data-link]")) {
        const d = Studio.desktopApi();
        if (!d || typeof d.choose_file !== "function") return;
        const res = await d.choose_file("audio");
        const paths = !res ? [] : Array.isArray(res) ? res.map((x) => (typeof x === "string" ? x : x.path)) : [res.path];
        const path = paths.filter(Boolean)[0];
        if (!path) return;
        try {
          const v = await api("PUT", `/api/versions/${id}/link`, { path });
          mergeVersion(v);
          paintVersions();
          toast("Original linked — turn Freeze off to stop using the portal copy");
        } catch (_) { /* api toasts */ }
        return;
      }
      if (e.target.closest("[data-analyse]")) {
        try {
          const v = await api("POST", `/api/versions/${id}/analyse`, {});
          mergeVersion(v);
          paintVersions();
          paintStats();
          pollBounce();
          toast("Analyse bounce started — full file, WAVs can take a bit longer than MP3s");
        } catch (_) { /* api toasts */ }
        return;
      }
      if (e.target.closest("[data-del]")) {
        const v = byId(id);
        const ok = await askConfirm({
          title: "Delete this version?",
          message: v.linked
            ? `“${v.label}” and its comments will be removed from the portal. The original file on disk stays.`
            : `“${v.label}” and its comments will be permanently removed.`,
          confirmLabel: "Delete version",
        });
        if (ok) await removeVersion(id);
      }
    });
    $("#apVersions").addEventListener("change", async (e) => {
      const row = e.target.closest(".ap-ver");
      if (!row) return;
      const id = +row.dataset.id;
      if (e.target.matches("[data-freeze]")) {
        const want = e.target.checked;
        halt();
        const audio = els.get(id);
        if (audio) { audio.pause(); audio.removeAttribute("src"); audio.load(); }
        await new Promise((resolve) => setTimeout(resolve, 80));
        try {
          const v = await api("PUT", `/api/versions/${id}/freeze`, { frozen: want });
          mergeVersion(v);
          if (audio) audio.src = `${v.url}?t=${Date.now()}`;
          paintVersions();
          toast(want ? "Frozen — this version is copied into the portal" : "Using the original file again");
        } catch (_) {
          if (audio && byId(id)) audio.src = byId(id).url;
          e.target.checked = !want;
        }
        return;
      }
      if (!e.target.classList.contains("ap-ver-label")) return;
      const label = e.target.value.trim();
      if (!label) { e.target.value = byId(id).label; return; }
      const v = await api("PUT", `/api/versions/${id}`, { label });
      byId(id).label = v.label;
      paintAB();
      paintSpectrum();
    });
    $("#apVersions").addEventListener("keydown", (e) => {
      if (e.target.classList.contains("ap-ver-label") && e.key === "Enter") { e.preventDefault(); e.stopPropagation(); e.target.blur(); }
    });

    async function removeVersion(id) {
      halt();
      const res = await api("DELETE", `/api/versions/${id}`);
      Studio.offerUndo(res);
      const e = els.get(id); if (e) { e.src = ""; els.delete(id); }
      versions = versions.filter((v) => v.id !== id);
      comments = comments.filter((c) => c.audio_id !== id);
      if (slotB === id) slotB = null;
      if (slotA === id) { slotA = slotB || (versions.length ? versions[versions.length - 1].id : null); if (slotB === slotA) slotB = null; }
      cur = "A";
      refreshAll();
      onChange();
    }

    /* ---------- upload + analysis ---------- */
    async function addLinked(paths) {
      const list = (paths || []).filter(Boolean);
      if (!list.length) return;
      drop.classList.add("busy");
      drop.querySelector(".ap-drop-msg").textContent = list.length === 1 ? "Linking file…" : `Linking ${list.length} files…`;
      try {
        const res = await api("POST", `/api/tracks/${track.id}/versions/from-paths`, { paths: list });
        for (const err of res.errors || []) toast(err, true);
        for (const v of res.versions || []) {
          versions.push(v);
          if (versions.length === 1 || !slotA) slotA = v.id;
          else { halt(); slotA = v.id; if (slotB === v.id) slotB = null; cur = "A"; }
          refreshAll();
          onChange();
          if (!v.missing) runAnalysis(v, null);
        }
      } finally {
        drop.classList.remove("busy");
        resetDropMsg();
      }
    }

    async function pickFiles() {
      const d = Studio.desktopApi();
      if (d && typeof d.choose_file === "function") {
        const res = await d.choose_file("audio");
        const paths = !res ? [] : Array.isArray(res) ? res.map((x) => (typeof x === "string" ? x : x.path)) : [res.path];
        await addLinked(paths.filter(Boolean));
        return;
      }
      fileIn.click();
    }

    async function addFiles(files) {
      const list = [...files].filter((f) => {
        if (!(f.type.startsWith("audio/") || AUDIO_RE.test(f.name))) { toast(`${f.name} doesn't look like audio`, true); return false; }
        if (f.size > MAX_BYTES) { toast(`${f.name} is over 250 MB`, true); return false; }
        return true;
      });
      for (const f of list) {
        drop.classList.add("busy");
        drop.querySelector(".ap-drop-msg").textContent = `Uploading ${f.name}…`;
        try {
          const fd = new FormData();
          fd.append("file", f);
          fd.append("label", f.name.replace(/\.[^.]+$/, "").slice(0, 60));
          const v = await api("POST", `/api/tracks/${track.id}/versions`, fd);
          versions.push(v);
          if (versions.length === 1 || !slotA) slotA = v.id;
          else { halt(); slotA = v.id; if (slotB === v.id) slotB = null; cur = "A"; }
          refreshAll();
          onChange();
          runAnalysis(v, f);
        } finally {
          drop.classList.remove("busy");
          resetDropMsg();
        }
      }
    }
    function resetDropMsg() {
      const linked = !!Studio.desktopApi();
      drop.querySelector(".ap-drop-msg").innerHTML = linked
        ? `<b>Drop audio here</b> or <button type="button" class="linkish" id="apPick">browse</button> to link the original`
        : `<b>Drop audio here</b> or <button type="button" class="linkish" id="apPick">browse</button> — each file becomes a new version`;
    }

    function runAnalysis(v, file) {
      if (analysing.has(v.id)) return;
      analysing.add(v.id);
      paintStats(); busyNote();
      queueAnalysis(async () => {
        try {
          const buf = file ? await file.arrayBuffer() : await (await fetch(v.url)).arrayBuffer();
          const r = await analyse(buf);
          const saved = await api("PUT", `/api/versions/${v.id}`, r);
          Object.assign(byId(v.id) || {}, saved);
        } catch (_) {
          failed.add(v.id);
        } finally {
          analysing.delete(v.id);
          if (!destroyed) { refreshAll(); busyNote(); }
        }
      });
    }
    function busyNote() {
      const v = view();
      busy.hidden = !(v && analysing.has(v.id));
      busy.textContent = "Analysing…";
    }

    /* ---------- overall refresh ---------- */
    function refreshAll() {
      const has = versions.length > 0;
      main.hidden = !has;
      drop.classList.toggle("compact", has);
      if (has) {
        if (!byId(slotA)) slotA = versions[versions.length - 1].id;
        for (const id of activeIds()) elOf(id);
        applyMix();
        paintAB(); paintVersions(); paintStats(); paintComments(); paintLoop(); paintTime(); busyNote();
        requestAnimationFrame(draw);
      }
      resetDropMsgIfIdle();
    }
    function resetDropMsgIfIdle() { if (!drop.classList.contains("busy")) resetDropMsg(); }

    /* ---------- drop zone ---------- */
    root.addEventListener("click", (e) => {
      if (e.target.closest("#apPick")) { e.preventDefault(); e.stopPropagation(); pickFiles(); }
    });
    drop.addEventListener("click", (e) => { if (!e.target.closest("button")) pickFiles(); });
    fileIn.addEventListener("change", () => { if (fileIn.files.length) addFiles(fileIn.files); fileIn.value = ""; });
    root.addEventListener("dragover", (e) => { if ([...(e.dataTransfer?.types || [])].includes("Files")) { e.preventDefault(); drop.classList.add("over"); } });
    root.addEventListener("dragleave", (e) => { if (!root.contains(e.relatedTarget)) drop.classList.remove("over"); });
    let desktopDropTimer = null;
    let lastDesktopDrop = "";
    let lastDesktopDropAt = 0;
    const onDesktopDrop = (e) => {
      const paths = Array.isArray(e.detail) ? e.detail.filter(Boolean) : [];
      if (!paths.length || destroyed) return;
      const key = paths.join("|");
      if (key === lastDesktopDrop && Date.now() - lastDesktopDropAt < 1500) return;
      lastDesktopDrop = key;
      lastDesktopDropAt = Date.now();
      if (desktopDropTimer) { clearTimeout(desktopDropTimer); desktopDropTimer = null; }
      addLinked(paths);
    };
    window.addEventListener("studio-desktop-drop", onDesktopDrop);
    root.addEventListener("drop", (e) => {
      if (!e.dataTransfer?.files?.length) return;
      e.preventDefault(); drop.classList.remove("over");
      if (Studio.desktopApi()) {
        if (desktopDropTimer) clearTimeout(desktopDropTimer);
        desktopDropTimer = setTimeout(() => {
          desktopDropTimer = null;
          toast("Couldn't read that file's location. Use browse to link the original.", true);
        }, 1500);
        return;
      }
      addFiles(e.dataTransfer.files);
    });

    /* ---------- start ---------- */
    refreshAll();
    Studio.desktop(() => { resetDropMsg(); if (versions.length) paintVersions(); });
    if (versions.some((v) => v.bounce_status === "pending")) pollBounce();
    // older uploads (or files whose analysis never finished) get analysed once, in the background
    versions.filter((v) => (!v.analysed || v.changed) && !v.missing).forEach((v) => runAnalysis(v, null));

    return {
      destroy() {
        destroyed = true;
        stopBouncePoll();
        cancelAnimationFrame(raf);
        document.removeEventListener("keydown", onKey);
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("studio-desktop-drop", onDesktopDrop);
        if (desktopDropTimer) clearTimeout(desktopDropTimer);
        for (const e of els.values()) { e.pause(); e.src = ""; }
        els.clear();
      },
      stop: halt,
      /* called when the tab becomes visible so the canvas can size itself */
      show() { requestAnimationFrame(() => { draw(); paintMarkers(); paintSpectrum(); }); },
      get count() { return versions.length; },
    };
  }

  // Global halt for restore: the open panel registers itself here.
  let activePanel = null;
  Studio.audioPanel = (root, track, opts = {}) => {
    const panel = audioPanel(root, track, opts);
    activePanel = panel;
    const destroy = panel.destroy;
    panel.destroy = () => { if (activePanel === panel) activePanel = null; destroy(); };
    return panel;
  };
  Studio.stopAudio = () => { if (activePanel) activePanel.stop(); };
})();
