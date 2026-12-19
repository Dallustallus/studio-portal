# Studio Portal — version history

Bump `app/version.py` (`APP_VERSION`) and add a section here whenever we ship a meaningful set of changes.
Newest version first. Use: **Features** / **Changes** / **Bugs**.

---

# Version 0.8

## Features

- Settings → **Network**: choose who can open the portal. Default is this PC only (`127.0.0.1`). Optional LAN bind (`0.0.0.0` or one address on this machine) so a phone on the same network can use it. Shows the URL to type on the phone. Restart required. Still no login.

## Changes

- Browser mode (`run.py`) now defaults to `127.0.0.1` instead of `0.0.0.0`. `HOST` still overrides. Preference lives in `%APPDATA%\StudioPortal\launcher.json`.

## Bugs

- (None specific to this release.)

---

# Version 0.7

## Features

- Optional **web search** for Producer chat (Settings → Assistant). Off by default. When on, chat searches public pages (DuckDuckGo Lite + the existing public-only fetch), cites hits as [n] with links, and still prefers manuals and bounce numbers when they conflict. Ask this plug-in stays manuals-only.

## Changes

- Grounding: chat cannot browse unless web search is enabled.

## Bugs

- (None specific to this release.)

---

# Version 0.6

## Features

- Producer chat **streams** the reply as the model generates it, then formats markdown when done.
- **Grounding rules**: bounce / mix questions use the track’s measured stats; Cubase/plug-in manuals are not cited for loudness, width, or spectrum. Unsourced advice is labelled.

## Changes

- Chat is still local-only: no internet browsing (vendor-page fetch stays a separate catalogue feature).

## Bugs

- (None specific to this release.)

---

# Version 0.5

## Features

- **Analyse bounce** (Audio tab, per version): on-demand spectral balance (low/mid/high %), stereo width, estimated BPM/key via optional `librosa` (`requirements-analyse.txt`). Browser LUFS/peak unchanged.
- Board cards show latest LUFS and bounce width when available.
- Producer chat track context includes loudness + bounce stats so the assistant can comment on the mix.
- BPM / key from bounce fill the track fields **only when empty** (never overwrite).

## Changes

- Version bump to 0.5; ROADMAP / AGENTS / README note the optional analyse deps.

## Bugs

- Stats panel no longer hides bounce results while browser loudness is still analysing a large WAV; bounce Analyse uses the full file (no duration cap). Large WAVs take longer than MP3s because there is more audio to decode.
- Analyse bounce shows live progress (loading %, then width / spectrum / BPM / key).
- Loudness/peak notes moved to hover tooltips on each stat. Key estimate reuses the spectrum so Analyse bounce does not sit at 90%; progress polling no longer freezes if the database is briefly busy.
- Bounce progress polling no longer makes a finished LUFS reading look like “Analysing loudness…” (lite version fetch).
- Producer chat and Ask this plug-in render markdown preview (including tables and rules), not raw `|` / `---` source.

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
