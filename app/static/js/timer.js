/* Global time tracker: one timer at a time, kept on the server so it survives reloads.
   Shows a live widget in the top bar and lets the track editor start / stop it. */
(() => {
  const { api, esc, fmtHMS } = Studio;
  const widget = document.getElementById("timerWidget");
  let running = null;      // {id, track_id, title, project_id, elapsed}
  let fetchedAt = 0;
  const listeners = new Set();

  const elapsed = () => (running ? running.elapsed + (Date.now() - fetchedAt) / 1000 : 0);

  function paint() {
    if (!widget) return;
    widget.hidden = !running;
    if (!running) { document.title = document.title.replace(/^● [\d:]+ · /, ""); return; }
    widget.href = `/projects/${running.project_id || ""}?track=${running.track_id}`;
    widget.querySelector(".tw-title").textContent = running.title;
    widget.querySelector(".tw-time").textContent = fmtHMS(elapsed());
  }

  function set(data) {
    running = data && data.running ? data.running : null;
    fetchedAt = Date.now();
    paint();
    listeners.forEach((fn) => fn(running));
  }

  async function refresh() {
    try { set(await (await fetch("/api/timer")).json()); } catch (_) { /* offline: keep ticking */ }
  }

  setInterval(() => { paint(); listeners.forEach((fn) => fn(running)); }, 1000);
  setInterval(refresh, 45000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });

  if (widget) {
    widget.querySelector(".tw-stop").addEventListener("click", async (e) => {
      e.preventDefault(); e.stopPropagation();
      await Studio.timer.stop();
      Studio.toast("Timer stopped");
    });
  }

  Studio.timer = {
    get running() { return running; },
    elapsed,
    on(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    refresh,
    async start(trackId) { set(await api("POST", `/api/tracks/${trackId}/timer/start`)); },
    async stop() { set(await api("POST", "/api/timer/stop")); },
  };
  refresh();
})();
