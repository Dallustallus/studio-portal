# Studio Portal — version history

Bump `app/version.py` (`APP_VERSION`) and add a section here whenever we ship a meaningful set of changes.
Newest version first. Use: **Features** / **Changes** / **Bugs**.

---

# Version 0.4

## Features

- Producer assistant (Settings → Assistant): OpenAI-compatible API, chat + embedding models, connection test; API key stored with Windows DPAPI.
- Plug-in manuals: attach PDFs, chunk + embed for RAG; **Ask this plug-in** in the drawer with citations.
- Studio manuals library: upload or watch a docs folder (recursive); category from subfolder names (`Cubase` / `Mastering` / …); retag in Settings; ~5 min auto re-scan when watch is on.
- **Producer chat** (`/chat`): catalogue + optional track context + manuals RAG; ChatGPT-style layout; Copy on answers; session restore when leaving the page; animated Thinking indicator.
- Live RAG index progress (`Extracting…` / `Indexing… N/M`) for plug-in and studio manuals.
- Licence serials (and assistant API key) encrypted at rest via DPAPI on Windows.

## Changes

- Producer chat answers use the full main width; compose box stays ~40rem centered; user bubbles right-aligned.
- ROADMAP / AGENTS updated for Phase 6 progress and optional chat threads later.
- Versioning: `app/version.py` + `VERSION.md`; shown in sidebar (`v0.4`), Settings → About, and the desktop window title.

## Bugs

- Fixed studio manual indexing crash (`name 'json' is not defined`).

---

# Version 0.3

## Features

- Desktop app (`desktop.py`): WebView2 window, tray, single-instance, native file/folder dialogs, Start with Windows, window size/position persisted.
- Data folder preference (`%APPDATA%\StudioPortal` / launcher); first-run import of an existing `instance/`.
- Suggest plug-ins from `.cpr`; Cubase mtime refresh; board auto-refresh in desktop mode.
- Phases 1–3 portal modules in daily use (projects/tracks, plug-in catalogue, settings, backup/undo).

## Changes

- Browser mode (`run.py`) kept working alongside desktop.
- Packaging scripts / requirements for desktop and frozen builds.

## Bugs

- (Baseline release — see git / prior notes for earlier fixes.)
