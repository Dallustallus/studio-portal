"""Studio Portal as a desktop app (Windows): the same Flask app in a native WebView2 window.

    python desktop.py

`run.py` still serves the portal to a normal browser; both use the same code and data.
Environment:
    STUDIO_INSTANCE       data folder (database, uploads, backups). Default: ./instance when running from
                          source and it exists, otherwise %APPDATA%\\StudioPortal.
    STUDIO_DESKTOP_PORT   preferred local port (default 5056). A fixed port keeps the page's
                          localStorage (view settings etc.) between launches; a free one is used if it is busy.
    STUDIO_DEBUG=1        open the WebView developer tools.
"""
import datetime
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

HOST = "127.0.0.1"
DEFAULT_PORT = 5056
OPENABLE = {".cpr", ".pdf"}  # files the page may ask us to open with their default program


def _data_dir() -> Path:
    env = os.environ.get("STUDIO_INSTANCE")
    if env:
        return Path(env)
    if not getattr(sys, "frozen", False):
        local = Path(__file__).resolve().parent / "instance"
        if local.is_dir():
            return local
    return Path(os.environ.get("APPDATA") or Path.home()) / "StudioPortal"


def _pick_port() -> int:
    want = int(os.environ.get("STUDIO_DESKTOP_PORT", DEFAULT_PORT))
    for port in (want, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((HOST, port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("no free local port")


class Bridge:
    """Exposed to the page as window.pywebview.api.* (public methods only).

    pywebview walks every public attribute of this object to build the JS API. A public `window`
    attribute makes it recurse through the .NET window.native tree and freezes the UI, so state
    here must be underscore-prefixed (pywebview skips those).
    """

    def __init__(self):
        self._window = None

    def ping(self):
        return True

    def choose_file(self, kind="cpr"):
        """Native open dialog. Returns {path, modified} or None if cancelled."""
        import webview

        types = {"cpr": ("Cubase projects (*.cpr)", "All files (*.*)"), "any": ("All files (*.*)",)}.get(kind, ("All files (*.*)",))
        res = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False, file_types=types)
        if not res:
            return None
        p = Path(res[0])
        try:
            modified = datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")
        except OSError:
            modified = ""
        return {"path": str(p), "modified": modified}

    def choose_folder(self):
        import webview

        res = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return str(res[0]) if res else None

    def open_path(self, path):
        """Open a .cpr/.pdf with its default program (Cubase for .cpr)."""
        p = Path(str(path or "")).expanduser()
        if p.suffix.lower() not in OPENABLE:
            return {"ok": False, "error": "That file type can't be opened from here."}
        if not p.is_file():
            return {"ok": False, "error": "File not found: " + str(p)}
        os.startfile(str(p))  # noqa: S606 - extension allow-listed above
        return {"ok": True}

    def reveal(self, path):
        """Show a file (or folder) in Windows Explorer."""
        p = Path(str(path or "")).expanduser()
        if p.is_file():
            subprocess.Popen(f'explorer /select,"{p}"')
        elif p.is_dir():
            os.startfile(str(p))  # noqa: S606
        else:
            return {"ok": False, "error": "Not found: " + str(p)}
        return {"ok": True}


def main():
    data = _data_dir()
    data.mkdir(parents=True, exist_ok=True)
    os.environ["STUDIO_INSTANCE"] = str(data)

    import webview
    from werkzeug.serving import make_server

    from app import create_app

    app = create_app()
    port = _pick_port()
    server = make_server(HOST, port, app, threaded=True)
    threading.Thread(target=server.serve_forever, name="studio-server", daemon=True).start()

    webview.settings["ALLOW_DOWNLOADS"] = True  # backups and CSV exports are downloads
    bridge = Bridge()
    bridge._window = webview.create_window(
        "Studio Portal",
        f"http://{HOST}:{port}/",
        js_api=bridge,
        width=1440,
        height=900,
        min_size=(1000, 650),
    )
    try:
        webview.start(
            storage_path=str(data / "webview"),  # WebView2 profile (localStorage, cache) lives with the data
            debug=os.environ.get("STUDIO_DEBUG") == "1",
        )
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
