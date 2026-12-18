/* Keyboard shortcuts. Press ? for the list. Ignored while typing or when a dialog is open. */
(() => {
  const GO = {
    h: ["Home", "/"], j: ["Producer chat", "/chat"], p: ["Projects & Tracks", "/projects/"], c: ["Plug-in Catalogue", "/plugins/"],
    l: ["Collections", "/plugins/collections"], r: ["Plug-in Reports", "/plugins/reports"],
    a: ["Activity", "/activity"], s: ["Settings", "/settings"],
  };
  const NEW = [
    ["#newTrack", "New track"], ["#addPlugin", "Add plug-in"], ["#newColl", "New collection"], ["#tplAdd", "New template"],
  ];
  let pendingG = 0;

  const typing = () => {
    const a = document.activeElement;
    return a && (/INPUT|TEXTAREA|SELECT/.test(a.tagName) || a.isContentEditable);
  };
  const dialogOpen = () => document.querySelector(".modal-back, .lightbox:not([hidden]), .drawer:not([hidden])");

  function help() {
    const row = (k, d) => `<tr><td>${k.map((x) => `<kbd>${x}</kbd>`).join(" ")}</td><td>${Studio.esc(d)}</td></tr>`;
    Studio.openModal({
      title: "Keyboard shortcuts", width: 460, html: `<table class="kbd-table">
        ${row(["Ctrl", "K"], "Search everything")}
        ${row(["/"], "Filter the board or the catalogue")}
        ${row(["n"], "New track / plug-in / collection on the current page")}
        ${row(["Ctrl", "Z"], "Undo the last delete (while the Undo message is showing)")}
        ${row(["?"], "This list")}
        <tr><td colspan="2" class="kbd-sep">Go to… (press g, then a letter)</td></tr>
        ${Object.entries(GO).map(([k, [n]]) => row(["g", k], n)).join("")}
      </table>`,
    });
  }

  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || typing() || dialogOpen()) return;
    const k = e.key;
    if (pendingG && Date.now() - pendingG < 1200 && GO[k]) { e.preventDefault(); pendingG = 0; location.href = GO[k][1]; return; }
    pendingG = 0;
    if (k === "g") { pendingG = Date.now(); return; }
    if (k === "?") { e.preventDefault(); help(); return; }
    if (k === "n") {
      for (const [sel] of NEW) {
        const b = document.querySelector(sel);
        if (b && !b.disabled && b.offsetParent) { e.preventDefault(); b.click(); return; }
      }
    }
  });
})();
