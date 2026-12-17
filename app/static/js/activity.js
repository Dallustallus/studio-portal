/* Activity page: grouped by day, filter by kind, "Show older" pages back through history. */
(() => {
  const { esc } = Studio;
  const body = document.getElementById("actBody");
  const more = document.getElementById("actMore");
  const PAGE = 100;
  let kind = "", oldest = 0, lastDay = "", list = null;

  const parse = (at) => new Date(at.replace(" ", "T") + "Z");     // stored as UTC
  const dayLabel = (d) => {
    const midnight = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const diff = Math.round((midnight(new Date()) - midnight(d)) / 86400000);
    if (diff === 0) return "Today";
    if (diff === 1) return "Yesterday";
    return d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric" });
  };

  function rowHtml(a) {
    const d = parse(a.at);
    const t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const label = a.label ? (a.url ? `<a href="${esc(a.url)}">${esc(a.label)}</a>` : esc(a.label)) : "";
    return `<li class="act-row"><span class="act-time mono">${t}</span><i class="act-kind ${esc(a.kind)}" title="${esc(a.kind)}"></i>
      <span class="act-text">${esc(a.action)} ${label}${a.detail ? ` <span class="act-detail">· ${esc(a.detail)}</span>` : ""}</span></li>`;
  }

  async function load(reset) {
    if (reset) { body.innerHTML = ""; oldest = 0; lastDay = ""; list = null; }
    const qs = new URLSearchParams({ limit: PAGE });
    if (kind) qs.set("kind", kind);
    if (oldest) qs.set("before", oldest);
    const res = await fetch(`/api/activity?${qs}`);
    const items = await res.json();
    const hasMore = items.length > PAGE;
    const shown = items.slice(0, PAGE);
    if (!shown.length && reset) { body.innerHTML = `<div class="empty">Nothing here yet — changes you make will show up here.</div>`; more.hidden = true; return; }
    for (const a of shown) {
      const day = dayLabel(parse(a.at));
      if (day !== lastDay) {
        lastDay = day;
        body.insertAdjacentHTML("beforeend", `<h2 class="act-day">${esc(day)}</h2><ul class="act-list"></ul>`);
        list = body.lastElementChild;
      }
      list.insertAdjacentHTML("beforeend", rowHtml(a));
    }
    oldest = shown[shown.length - 1].id;
    more.hidden = !hasMore;
  }

  document.getElementById("actFilter").addEventListener("click", (e) => {
    const b = e.target.closest("[data-kind]");
    if (!b) return;
    document.querySelectorAll("#actFilter [data-kind]").forEach((x) => x.classList.toggle("active", x === b));
    kind = b.dataset.kind;
    load(true);
  });
  more.addEventListener("click", () => load(false));
  load(true);
})();
