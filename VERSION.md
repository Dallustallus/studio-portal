# Studio Portal — version history

Bump `app/version.py` (`APP_VERSION`) and add a section here whenever we ship a meaningful set of changes.
Newest version first. Use: **Features** / **Changes** / **Bugs**.

---

# Version 0.38

## Changes

- Web fetches connect to the address that was checked, including after redirects.
- Desktop open and reveal only work for paths the portal already knows. Path APIs that read this PC’s disk are limited to this PC.
- A Flask secret key is stored in the data folder when `SECRET_KEY` is not set.

---

# Version 0.37

## Changes

- Analyse bounce runs one file at a time. Extra requests wait their turn.
- Files longer than 20 minutes, or larger than 800 MB, are refused.
- An analysis that was running when the app stopped is marked interrupted so the Audio tab does not keep waiting.

---

# Version 0.36

## Changes

- Manual search ranks excerpts by meaning and by the distinctive words in the question. A named plug-in prefers that plug-in’s manual.

---

# Version 0.35

## Features

- Producer chat can shortlist owned plug-ins for questions that do not use the catalogue’s tag words. Meaning matches are combined with tags, names and descriptions.

---

# Version 0.34

## Features

- Audio versions now store maximum short-term loudness and loudness range (LRA), shown under **More**. Opening the Audio tab remeasures older versions.
- A/B comparison reports loudness, LRA and the sample-peak difference after matching loudness. Spectrum curves stay peak-scaled tone. A loudness difference is flagged so tone is not judged from level alone.

---

# Version 0.33

## Features

- Linked Cubase projects are checked in the background, so the last-saved date updates after Cubase saves the `.cpr`.
- Settings → Plug-in catalogue remembers the last report imported by path. **Re-import last report** previews that file again and still waits for you to apply.
- Opening a track, or refreshing its Cubase date, fills an empty BPM from the project tempo. A BPM or key that is already set is left alone. Project key is not read from the `.cpr` yet.

---

# Version 0.32

## Bugs

- A mix that was copied into the portal stayed frozen, and Freeze could not be turned off. **Link original** on that version remembers the bounce on disk, and Freeze can then be turned off. Desktop drops no longer fall back to copying the file.

---

# Version 0.31

## Bugs

- Desktop drops copied the WAV into the portal, so the new version showed Freeze on and could not be unfrozen. Drop now links the original bounce, the same as browse.

---

# Version 0.30

## Features

- Desktop browse links an audio version to the original bounce instead of copying the WAV. **Freeze** copies that version into the portal; turning Freeze off removes the copy when the original is still there. Browser upload still copies the file.

---

# Version 0.29

## Features

- Producer chat shortlists plug-ins you own from function tags, descriptions, notes, favourites, ratings and usage history, then prefers manuals for those candidates. Suggestions should say which catalogue source supports them. If nothing matches, chat is told the catalogue does not show a match, and it should not recommend a plug-in you do not own.

---

# Version 0.28

## Features

- A/B compare measures B minus A when both versions have Analyse bounce results: loudness, peak, width, correlation, clips, bands, spectrum and aligned sections. **More** shows one short comparison line. **Ask** during A/B sends both versions to Producer chat, which describes the differences and where to listen without declaring a winner.

---

# Version 0.27

## Features

- Analyse bounce stores a reduced spectrogram: the whole-song 48-bin curve, plus a 16-bin log spectrum on each timed section. Each curve is dB relative to that curve’s own peak. Producer chat receives the labelled numbers so a review can talk about tone over time. Re-run Analyse bounce on older versions to fill section curves.

---

# Version 0.26

## Features

- Analyse bounce also measures timed sections: bar-aligned when BPM is known, otherwise about eight equal parts. Each slice has relative level, width, correlation, 7-band shares and clip count. The Audio tab lists them under **More**, and clicking a row seeks the waveform. Producer chat can talk about how the mix develops. Re-run Analyse bounce on older versions to fill sections. Section level is not LUFS.

---

# Version 0.25

## Changes

- Sidebar rows have a small gap so hover and active highlights no longer touch.

---

# Version 0.24

## Features

- Producer chat model picker: each local or cloud server opens a submenu of that server’s models. Picking a model switches the server and saves the choice.

---

# Version 0.23

## Changes

- Audio tab stays on the loudness line by default. **More** opens bounce stats, the 7-band shares and the spectrum. Starting A/B opens **More** so the overlay is next to playback.

---

# Version 0.22

## Features

- Audio tab **Spectrum**: Analyse bounce stores a log-frequency curve. The graph shows the current version, and when A/B is on it overlays both versions so mixdowns and masters can be compared by tone. Curves are scaled to each file’s peak. Older analysed versions still show the 7-band overlay until re-analysed.

---

# Version 0.21

## Changes

- Producer chat header matches the rest of the app: **Track context** is a search field in the toolbar, and **New chat** is a compact pill beside it.

---

# Version 0.20

## Features

- Producer chat sends the current conversation so follow-up questions can refer to earlier answers. **New chat** clears the thread. History is kept in full until a size cap drops the oldest turns.

---

# Version 0.19

## Features

- Tracks have a genre dropdown on the Details tab, with Other for a custom name. Genre shows on board cards, is searchable and exported, and is included in Producer chat context.

---

# Version 0.18

## Features

- Settings → Assistant can add Anthropic. Chat uses Claude’s native Messages API (`x-api-key`, `/v1/messages`), not the OpenAI compatibility layer. Producer chat can pick Claude like any other server. Manuals stay indexed on the embeddings server.

## Bugs

- Testing a cloud chat server now hits that server, not the embeddings host.

---

# Version 0.17

## Features

- Settings → Assistant can keep several OpenAI-compatible chat servers, local or cloud. Producer chat has a model picker, like Cursor, to switch between them. Manuals stay indexed on the chosen embeddings server.

---

# Version 0.16

## Bugs

- Producer chat web search keeps pages that match the question, drops grammar and shopping hits, and no longer treats “Client Challenge” walls as sources. Mix questions skip Cubase manual chunks. Replies list only the citations they actually used.

---

# Version 0.15

## Bugs

- Producer chat keeps the compact “Thinking…” bubble until the first reply text arrives, instead of switching early to an empty wide waiting bubble.

---

# Version 0.14

## Bugs

- A bounce or master review no longer searches the web, so unrelated pages are not cited. Chat is told to cite [1], [2] only when sources exist, and to write a short review instead of a pass/fail checklist.

---

# Version 0.13

## Changes

- Producer chat now reads bounce numbers as linear power shares, typical stereo width, and commercial loudness, so a finished master or reference is not treated as bass-heavy, high-less, or almost mono.

---

# Version 0.12

## Bugs

- Producer chat no longer sends Unsloth the Settings key placeholder. A rejected or missing Unsloth API key now tells you to paste a current `sk-unsloth-…` key in Settings → Assistant.

---

# Version 0.11

## Changes

- Audio tab stats sit on three rows: loudness, bounce summary, then the 7-band shares. **Ask** sits with the transport controls and uses the theme accent colour.

---

# Version 0.10

## Features

- Audio tab **Ask** opens Producer chat with that track and the version you are viewing, including its bounce numbers.
- Producer chat track context is a styled picker with live filter (title, artist, project) instead of the native dropdown. The list includes every non-archived track.

## Changes

- `/api/tracks/recent` returns all non-archived tracks so chat search can find any of them.

## Bugs

- (None specific to this release.)

---

# Version 0.9

## Features

- Analyse bounce also stores stereo correlation, clip count, and a 7-band energy share (sub / bass / low-mid / mid / presence / high / air). Shown on the Audio tab next to width and the old low/mid/high readout. The Audio tab also shows crest/PLR (sample peak minus LUFS) from the existing loudness numbers. Producer chat gets those bounce stats plus PLR. Re-run Analyse bounce on older versions to fill the new fields.

## Changes

- Chat mix-diagnosis still skips manuals; clip / correlation / spectrum questions count as bounce questions.

## Bugs

- (None specific to this release.)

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
