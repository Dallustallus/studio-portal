"""Studio Portal as a desktop app (Windows): the same Flask app in a native WebView2 window.

    python desktop.py

`run.py` still serves the portal to a normal browser; both use the same code and data.
Environment:
    STUDIO_INSTANCE       data folder (database, uploads, backups). Default: ./instance when running from
                          source and it exists, otherwise %APPDATA%\\StudioPortal.
    STUDIO_DESKTOP_PORT   preferred local port (default 5056). A fixed port keeps the page's
                          localStorage (view settings etc.) between launches; a free one is used if it is busy.
    HOST                  listen address override (same as browser mode). Otherwise Settings →
                          Settings → Network, default 127.0.0.1.
    STUDIO_DEBUG=1        open the WebView developer tools.
"""
import datetime
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5056
OPENABLE = {".cpr", ".pdf"}  # files the page may ask us to open with their default program
AUDIO_DROP_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".aiff", ".aif", ".webm"}
MUTEX_NAME = "Local\\StudioPortalDesktop"
DEFAULT_SIZE = (1440, 900)
MIN_SIZE = (1000, 650)
STARTUP_NAME = "Studio Portal.lnk"


def _bundle_root() -> Path:
    """Project / frozen-extract root (templates, static). Not for writable data."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def _icon_path() -> Path | None:
    """App icon next to the script, in assets/, or inside the frozen bundle."""
    candidates = [
        _bundle_root() / "assets" / "studio-portal.ico",
        Path(__file__).resolve().parent / "assets" / "studio-portal.ico",
    ]
    if getattr(sys, "frozen", False):
        candidates.insert(0, Path(sys.executable).resolve().parent / "assets" / "studio-portal.ico")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _data_dir() -> Path:
    # Shared rules with create_app / Settings (env → launcher.json → ./instance → default).
    if str(_bundle_root()) not in sys.path:
        sys.path.insert(0, str(_bundle_root()))
    from app.launcher import resolve_instance

    path, _src = resolve_instance()
    return Path(path)


def _pick_port(bind: str) -> int:
    want = int(os.environ.get("STUDIO_DESKTOP_PORT", DEFAULT_PORT))
    for port in (want, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((bind, port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("no free local port")


def _message(title: str, text: str, yes_no: bool = False) -> bool:
    """Windows MessageBox. Returns True for OK / Yes."""
    import ctypes

    MB_OK = 0
    MB_YESNO = 4
    MB_ICONINFORMATION = 0x40
    MB_ICONQUESTION = 0x20
    IDYES = 6
    flags = (MB_YESNO | MB_ICONQUESTION) if yes_no else (MB_OK | MB_ICONINFORMATION)
    result = ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    return result == IDYES if yes_no else True


def _choose_folder_tk(title: str) -> str | None:
    """Folder picker before the WebView window exists (stdlib tkinter)."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    path = filedialog.askdirectory(title=title, mustexist=True)
    root.destroy()
    return path or None


def _acquire_singleton():
    """Named mutex so a second desktop.py exits instead of starting a second backup scheduler."""
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return None
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return None
    return handle


def _looks_like_instance(folder: Path) -> bool:
    return (folder / "studio.db").is_file()


def _import_instance(src: Path, dest: Path) -> None:
    """Copy database + uploads (+ backups if present) into an empty data dir."""
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src / "studio.db", dest / "studio.db")
    for name in ("uploads", "backups"):
        s, d = src / name, dest / name
        if s.is_dir():
            if d.exists():
                shutil.rmtree(d)
            shutil.copytree(s, d)


def _window_state_path(data: Path) -> Path:
    return data / "window.json"


def _load_window_geometry(data: Path) -> dict:
    """Restore last width/height/x/y from the data folder."""
    try:
        raw = json.loads(_window_state_path(data).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key in ("width", "height", "x", "y"):
        val = raw.get(key)
        if isinstance(val, (int, float)):
            out[key] = int(val)
    # keep sizes sensible
    if "width" in out:
        out["width"] = max(MIN_SIZE[0], min(out["width"], 10000))
    if "height" in out:
        out["height"] = max(MIN_SIZE[1], min(out["height"], 10000))
    return out


def _save_window_geometry(data: Path, state: dict) -> None:
    path = _window_state_path(data)
    try:
        path.write_text(json.dumps(state, indent=0), encoding="utf-8")
    except OSError:
        pass  # nicety only


def _startup_dir() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / r"Microsoft\Windows\Start Menu\Programs\Startup"


def _startup_shortcut() -> Path:
    return _startup_dir() / STARTUP_NAME


def _start_with_windows_enabled() -> bool:
    return _startup_shortcut().is_file()


def _launch_command() -> tuple[str, str]:
    """Return (target, arguments) for a Startup shortcut."""
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve()), ""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pythonw if pythonw.is_file() else Path(sys.executable))
    script = str(Path(__file__).resolve())
    return exe, f'"{script}"'


def _set_start_with_windows(enabled: bool) -> None:
    link = _startup_shortcut()
    if not enabled:
        link.unlink(missing_ok=True)
        return
    target, args = _launch_command()
    icon = _icon_path()
    icon_loc = f"{icon},0" if icon else f"{target},0"
    _startup_dir().mkdir(parents=True, exist_ok=True)
    # WScript.Shell via PowerShell — no extra Windows dependency
    ps = f"""
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut('{str(link).replace("'", "''")}')
$s.TargetPath = '{target.replace("'", "''")}'
$s.Arguments = '{args.replace("'", "''")}'
$s.WorkingDirectory = '{str(Path(target).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent).replace("'", "''")}'
$s.IconLocation = '{icon_loc.replace("'", "''")}'
$s.Description = 'Studio Portal'
$s.Save()
"""
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        check=False,
        capture_output=True,
    )


def _maybe_import_data(data: Path) -> None:
    """If the data dir has no database yet, offer to import an old instance/ folder."""
    if (data / "studio.db").is_file():
        return
    if not _message(
        "Studio Portal",
        "No Studio Portal data was found in:\n"
        f"{data}\n\n"
        "Import an existing instance folder (with studio.db)?\n"
        "Choose No to start with an empty catalogue.",
        yes_no=True,
    ):
        return
    chosen = _choose_folder_tk("Choose an existing Studio Portal instance folder")
    if not chosen:
        return
    src = Path(chosen)
    if not _looks_like_instance(src):
        _message("Studio Portal", f"That folder has no studio.db:\n{src}")
        return
    if src.resolve() == data.resolve():
        return
    try:
        _import_instance(src, data)
        _message("Studio Portal", f"Imported data from:\n{src}")
    except OSError as e:
        _message("Studio Portal", f"Could not import that folder:\n{e}")
        (data / "studio.db").unlink(missing_ok=True)


class Bridge:
    """Exposed to the page as window.pywebview.api.* (public methods only).

    pywebview walks every public attribute of this object to build the JS API. A public `window`
    attribute makes it recurse through the .NET window.native tree and freezes the UI, so state
    here must be underscore-prefixed (pywebview skips those).
    """

    def __init__(self):
        self._window = None
        self._app = None
        self._do_quit = None  # set by _start_tray when the tray Quit handler exists

    def ping(self):
        return True

    def quit(self):
        """Fully exit the app (same as tray → Quit). Hiding the window alone does not quit."""
        if callable(self._do_quit):
            self._do_quit()
            return {"ok": True}
        try:
            if self._window is not None:
                self._window.destroy()
        except Exception:
            pass
        return {"ok": True}

    def choose_file(self, kind="cpr"):
        """Native open dialog. Returns {path, modified} or None if cancelled."""
        import webview

        types = {
            "cpr": ("Cubase projects (*.cpr)", "All files (*.*)"),
            "txt": ("Text files (*.txt)", "All files (*.*)"),
            "audio": ("Audio files (*.wav;*.mp3;*.m4a;*.aac;*.ogg;*.flac;*.aif;*.aiff)", "All files (*.*)"),
            "any": ("All files (*.*)",),
        }.get(kind, ("All files (*.*)",))
        multiple = kind == "audio"
        res = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=multiple, file_types=types)
        if not res:
            return None
        if multiple:
            return [{"path": str(Path(item))} for item in res]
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
        """Open a known .cpr/.pdf with its default program (Cubase for .cpr)."""
        if self._app is None:
            return {"ok": False, "error": "Desktop bridge is not ready."}
        from app.services.bridge_paths import allowed_open

        with self._app.app_context():
            p = allowed_open(path)
        if p is None:
            return {"ok": False, "error": "That file can't be opened from here."}
        os.startfile(str(p))  # noqa: S606 - path and extension checked above
        return {"ok": True}

    def reveal(self, path):
        """Show a known file or folder in Windows Explorer."""
        if self._app is None:
            return {"ok": False, "error": "Desktop bridge is not ready."}
        from app.services.bridge_paths import allowed_reveal

        with self._app.app_context():
            p = allowed_reveal(path)
        if p is None:
            return {"ok": False, "error": "That path can't be opened from here."}
        if p.is_file():
            subprocess.Popen(f'explorer /select,"{p}"')
        elif p.is_dir():
            os.startfile(str(p))  # noqa: S606
        else:
            return {"ok": False, "error": "Not found: " + str(p)}
        return {"ok": True}


def _set_window_icon(window, icon_file: Path) -> None:
    """Set the small/large Win32 icons so the taskbar matches the tray (dev runs use python.exe otherwise)."""
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return
    try:
        hwnd = int(window.native.Handle.ToInt64())  # WinForms handle via pythonnet
    except Exception:
        try:
            hwnd = int(window.native.Handle)
        except Exception:
            return
    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    WM_SETICON = 0x0080
    ICON_SMALL, ICON_BIG = 0, 1
    user32 = ctypes.windll.user32
    LoadImage = user32.LoadImageW
    LoadImage.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    LoadImage.restype = wintypes.HANDLE
    path = str(icon_file)
    for size, which in ((16, ICON_SMALL), (32, ICON_BIG)):
        handle = LoadImage(None, path, IMAGE_ICON, size, size, LR_LOADFROMFILE)
        if handle:
            user32.SendMessageW(hwnd, WM_SETICON, which, handle)


def _start_tray(window, port: int, icon_file: Path | None, bridge: Bridge | None = None, open_url: str | None = None):
    """Notification-area icon: show window, open browser, start with Windows, quit."""
    try:
        import pystray
        from PIL import Image
    except ImportError:
        return None

    if icon_file and icon_file.is_file():
        image = Image.open(icon_file)
    else:
        image = Image.new("RGBA", (64, 64), (232, 93, 74, 255))

    state = {"quitting": False}
    url = open_url or f"http://{DEFAULT_HOST}:{port}/"

    def show(icon=None, item=None):
        try:
            window.show()
            window.restore()
        except Exception:
            pass

    def open_browser(icon=None, item=None):
        webbrowser.open(url)

    def toggle_startup(icon, item):
        _set_start_with_windows(not _start_with_windows_enabled())

    tray_holder = {"icon": None}

    def quit_app(icon=None, item=None):
        state["quitting"] = True
        try:
            (icon or tray_holder["icon"]).stop()
        except Exception:
            pass
        try:
            window.show()
            window.destroy()
        except Exception:
            pass

    if bridge is not None:
        bridge._do_quit = quit_app

    menu = pystray.Menu(
        pystray.MenuItem("Open Studio Portal", show, default=True),
        pystray.MenuItem("Open in browser", open_browser),
        pystray.MenuItem(
            "Start with Windows",
            toggle_startup,
            checked=lambda item: _start_with_windows_enabled(),
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", quit_app),
    )
    tray = pystray.Icon("studio_portal", image, "Studio Portal", menu)
    tray_holder["icon"] = tray

    def on_closing():
        # Closing the window hides to the tray; Quit from the tray (or sidebar Exit) exits for real.
        if state["quitting"]:
            return True
        try:
            window.hide()
        except Exception:
            pass
        return False

    window.events.closing += on_closing
    threading.Thread(target=tray.run, name="studio-tray", daemon=True).start()
    return tray, state


def _bind_audio_drop(window) -> None:
    """WebView2 hides dropped file paths from JavaScript. Pass them to the page so a drop can link the original."""
    from webview.dom import DOMEventHandler

    def on_drop(event):
        files = ((event or {}).get("dataTransfer") or {}).get("files") or []
        paths = []
        for item in files:
            raw = (item or {}).get("pywebviewFullPath") or ""
            path = Path(raw)
            if path.suffix.lower() in AUDIO_DROP_EXT and path.is_file():
                paths.append(str(path))
        if not paths:
            return
        window.evaluate_js(
            "window.dispatchEvent(new CustomEvent('studio-desktop-drop', {detail: "
            + json.dumps(paths)
            + "}))"
        )

    def bind():
        window.dom.document.events.drop += DOMEventHandler(on_drop)

    window.events.loaded += bind


def main():
    mutex = _acquire_singleton()
    if mutex is None:
        _message("Studio Portal", "Studio Portal is already running.")
        sys.exit(1)

    data = _data_dir()
    data.mkdir(parents=True, exist_ok=True)
    _maybe_import_data(data)
    os.environ["STUDIO_INSTANCE"] = str(data)

    # When frozen, ensure the app package is importable from the extract dir.
    bundle = _bundle_root()
    if str(bundle) not in sys.path:
        sys.path.insert(0, str(bundle))

    import webview
    from werkzeug.serving import make_server

    from app import create_app
    from app.launcher import connect_host, resolve_bind

    bind, _src = resolve_bind()
    app = create_app()
    try:
        port = _pick_port(bind)
    except RuntimeError:
        if bind == DEFAULT_HOST:
            raise
        bind = DEFAULT_HOST
        port = _pick_port(bind)
    os.environ["STUDIO_BOUND"] = bind
    app.config["BOUND_HOST"] = bind
    server = make_server(bind, port, app, threaded=True)
    threading.Thread(target=server.serve_forever, name="studio-server", daemon=True).start()
    open_url = f"http://{connect_host(bind)}:{port}/"

    webview.settings["ALLOW_DOWNLOADS"] = True  # backups and CSV exports are downloads
    geom = _load_window_geometry(data)
    icon = _icon_path()
    win_kwargs = {
        "width": geom.get("width", DEFAULT_SIZE[0]),
        "height": geom.get("height", DEFAULT_SIZE[1]),
        "min_size": MIN_SIZE,
    }
    if "x" in geom and "y" in geom:
        win_kwargs["x"] = geom["x"]
        win_kwargs["y"] = geom["y"]

    from app.version import APP_NAME, APP_VERSION

    bridge = Bridge()
    bridge._app = app
    bridge._window = webview.create_window(
        f"{APP_NAME} {APP_VERSION}",
        open_url,
        js_api=bridge,
        **win_kwargs,
    )
    # pywebview 6 has no create_window(icon=…); set the Win32 icons after the window exists.
    if icon:
        def _apply_icon():
            _set_window_icon(bridge._window, icon)

        bridge._window.events.shown += _apply_icon
    # Track live size/position; write once after the window closes (avoids closing-event deadlocks).
    state = dict(geom)
    state.setdefault("width", win_kwargs["width"])
    state.setdefault("height", win_kwargs["height"])

    def _on_resized(width, height):
        state["width"], state["height"] = int(width), int(height)

    def _on_moved(x, y):
        state["x"], state["y"] = int(x), int(y)

    bridge._window.events.resized += _on_resized
    bridge._window.events.moved += _on_moved
    _bind_audio_drop(bridge._window)
    tray_bundle = _start_tray(bridge._window, port, icon, bridge, open_url)
    try:
        webview.start(
            storage_path=str(data / "webview"),  # WebView2 profile (localStorage, cache) lives with the data
            debug=os.environ.get("STUDIO_DEBUG") == "1",
        )
    finally:
        if tray_bundle:
            try:
                tray_bundle[0].stop()
            except Exception:
                pass
        _save_window_geometry(data, state)
        server.shutdown()
        try:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(mutex)
        except Exception:
            pass


if __name__ == "__main__":
    main()
