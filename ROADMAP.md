# Studio Portal — Roadmap

Legend: ✅ done · 🚧 in progress · ⬜ planned

Ideas are grouped by module. The order inside each group is roughly the order I'd build them.

---

## Phase 1 — Projects & Tracks  (current)

| | Feature | Notes |
|---|---------|-------|
| ✅ | **Audio versions** | Several audio files per track ("Mix v1", "Mix v2", "Master"), each with a label, upload date and loudness readout. Old single previews were migrated into versions. |
| ✅ | **Link original audio** | Desktop **drop** and **browse** link the bounce on disk. Browser upload still copies, because a browser file has no lasting path. **Freeze** copies a linked version into the portal; turning Freeze off removes that copy if the original is still there. A version that was copied earlier can use **Link original** so Freeze can be turned off. A linked version shows missing if the file moves, and follows the file if Cubase overwrites the same name. Delete leaves the original alone. Playback, waveform and Analyse bounce read the linked file. |
| ✅ | **A/B comparison** | Pick two versions, flip between them while playing in sync, optional loudness-matching so the louder one doesn't "win". |
| ✅ | **A/B measurement compare** | Compute B minus A from stored loudness and, when both versions are analysed, bounce numbers: loudness, peak, LRA, width, correlation, clips, bands, spectrum and aligned sections. When loudness differs, the line also shows the sample-peak difference after matching loudness. Audio tab **More** shows one short comparison line. Ask sends both versions to Producer chat. Chat describes the differences and areas to check by ear, and does not declare a winner. Louder or wider is a change, not an improvement. Spectrum curves stay peak-scaled tone. |
| ✅ | **Waveform player** | Waveform with click-to-seek, drag to set a loop region, play/stop with Space. |
| ✅ | **Timestamped comments** | "Snare too loud at 1:24" — click to jump, tick off when fixed. Markers show on the waveform. |
| ✅ | **Loudness readout** | Integrated loudness (LUFS, ITU-R BS.1770-4), sample peak, duration, max short-term loudness and LRA, calculated in the browser. Verified against the standard's tables and the EBU Tech 3341 test signals. |
| ✅ | **Analyse bounce** | On-demand button per audio version: 3-band + 7-band spectrum, stereo width and correlation, clip count, estimated BPM/key, and timed sections (`pip install -r requirements-analyse.txt`). Sections are bar-aligned when BPM is known. Fills empty track BPM/key only. Audio tab + Producer chat use the numbers (chat also gets crest/PLR, short-term loudness, LRA and section development). No true peak. |
| ✅ | **Spectrum A/B** | Audio tab overlays the log spectrum of the current version, and of both A/B versions when comparing mixdowns and masters. Curves are peak-scaled. Bounce stats and the graph sit behind **More**; A/B opens that panel. Chat gets the whole-song curve and the section spectra. No EQ-matching suggestions. |
| ✅ | **Reduced spectrogram** | Whole-song 48-bin curve plus a 16-bin log spectrum on each timed section, each relative to that slice’s peak. Producer chat gets both as labelled dB numbers so a review can talk about tone over time. 7-band shares stay as the short summary. Re-run Analyse bounce to fill section curves. Audio tab section curves can come later. |
| ✅ | **Cubase project link** | Path to the `.cpr`, plus a "last saved" date (read from the file you pick, or automatically if the path is visible to the server). Shown on cards. |
| ✅ | **Release checklist templates** | Reusable checklists (Recording, Mix, Master, Artwork, Metadata & release) that you apply to a track in one click. Manage them in Settings; save any checklist as a template. |
| ✅ | **Calendar & due-date view** | Month calendar, drag a track to another day to reschedule, "Unscheduled" list, overdue badges. |
| ✅ | **Collaborators & credits** | Per-track credits (name, role, split %), ISRC per track, UPC + release date per project, "copy credits" text. |
| ✅ | **Track genre** | Dropdown on the track Details tab (plus Other). Shown on board cards, searchable, exported, and included in Producer chat context. |
| ✅ | **Time tracking** | Start/stop timer per track that survives page reloads, manual time entries, totals per track and project, running timer shown in the top bar. |
| ✅ | **Archive** | Archive finished projects: hidden from the side menu and "All tracks", still reachable from "Archived" and fully restorable. |
| ✅ | **Project artwork** | Cover image per project, shown in the side menu, board header and project editor. |

---

## Phase 2 — Plug-in Catalogue ✅ done

| | Feature | Notes |
|---|---------|-------|
| ✅ | **Bulk image import** | Drop a folder of screenshots; match them to plug-ins by filename. Review screen before import; folder names help match generic file names. |
| ✅ | **Collections** | Hand-picked lists such as "Vocal chain" or "Mastering essentials". |
| ✅ | **Usage log** | Mark a plug-in as used on a track; see what you never use and what you rely on. |
| ✅ | **Failed plug-in report** | One page listing everything marked "not working", with notes and export. |
| ✅ | **Duplicate finder** | Show which plug-ins do the same job (e.g. 12 EQs) with a keep / retire flag. Also finds near-identical names. |
| ✅ | **Presets & notes** | Favourite settings per plug-in ("vocal air boost"). |
| ✅ | **License tracking** | Type, price, dates, serial, renewal reminders; totals report and CSV (serials never exported). |
| ✅ | **Auto-fetch details** | Reads the vendor page's description and preview image; you choose what to keep. Public addresses only. |
| ✅ | **Re-import diff** | Preview before applying; vanished plug-ins are flagged Missing (not deleted); history kept. |

---

## Phase 3 — Platform & quality of life ✅ done

| | Feature | Notes |
|---|---------|-------|
| ✅ | **Scheduled backups** | Runs inside the app (so it also works in a Windows app): daily or weekly, keep the last N, optional folder, catch-up after downtime, "Back up now". |
| ✅ | **Global search** | `Ctrl+K` across projects, tracks, plug-ins (incl. presets) and collections, plus page links. |
| ✅ | **Keyboard shortcuts** | `?` list, `g` + letter to navigate, `n` for "new" on the current page, `/` filter, `Ctrl+Z` undo. |
| ✅ | **Undo for deletes** | Undo toast; 14-day recycle bin with restore (files included). |
| ✅ | **Activity log** | What changed and when, by day, filterable, kept for a year. |
| ✅ | **Export** | CSV / JSON of plug-ins, tracks and everything; printable plug-in catalogue (vendor / function / collection). |
| ✅ | **Housekeeping** | `.gitignore`, git repo, automated tests (`tests/`). |
| — | ~~Mobile layout~~ | Not planned: the app is heading for a desktop window (Phase 5). |
| — | ~~Optional login~~ | Not planned: a local desktop app doesn't need one. LAN bind is opt-in; keep it on a trusted network. |

---

## Phase 4 — New modules

| | Module | Notes |
|---|--------|-------|
| ⬜ | **Sample library** | Index sample folders with tags, BPM, key and previews. |
| ⬜ | **Reference tracks** | Commercial tracks to compare against, with notes. |
| ⬜ | **Gear inventory** | Hardware, serial numbers, maintenance. |
| ⬜ | **Ideas inbox** | Quick capture of lyrics, voice memos, riffs → turn into a track. |
| ⬜ | **Release planner** | Distribution dates, streaming links, promotion checklist. |
| ⬜ | **Finances** | Income, expenses, royalty splits per project. |

---

---

## Phase 5 — Desktop app (pywebview, Windows)  ✅ daily use; installer UI later

The same Flask app, shown in a native window instead of a browser tab, with access to the local machine.

| | Feature | Notes |
|---|---------|-------|
| ✅ | **Window launcher** | `desktop.py`: pywebview + Werkzeug on 127.0.0.1:5056; closing the window stops the server. Single-instance mutex. |
| ✅ | **LAN bind (optional)** | Settings → Network. Default localhost. Opt-in LAN so a phone on the same network can open the portal. Restart required. No login — trusted network only. |
| ✅ | **Open in Cubase** | Track modal: Open in Cubase + Show in Explorer via the pywebview bridge. |
| ✅ | **Last saved from the file** | Server reads `.cpr` mtime when the path exists; board reloads every 60s while visible (skips open modals). |
| ✅ | **Native file dialogs** | `.cpr`, Cubase report `.txt`, auto-backup folder, bulk screenshot folder (browser file inputs remain as fallback). |
| ✅ | **Per-user data folder** | `./instance` if present, else `%APPDATA%\StudioPortal`; first empty dir can import an old `instance/`. |
| ✅ | **Packaging** | PyInstaller onedir via `build-desktop.ps1` → `dist\StudioPortal\StudioPortal.exe`. Icon / start-with-Windows / installer UI later. |
| ✅ | **Cubase integration** | Track modal button row (Choose / Refresh date / Open / Show in Explorer); **Suggest from .cpr** on the Plug-ins tab (heuristic scan → review checklist → add to usage, never automatic). Known `.cpr` paths are checked so last-saved updates after a Cubase save. Settings can re-import the last report after a preview. An empty BPM is filled from the project tempo; an existing BPM or key is left alone. Project key is still entered by hand. |

### Review follow-up (agreed order)

Work these in order. Later items wait until the current one is shipped.

| | Step | Notes |
|---|------|-------|
| ✅ | **1. Cubase polish** | Known `.cpr` paths are watched so last-saved updates after a Cubase save. **Re-import last report** previews the remembered file. An empty BPM is filled from the project tempo. Existing BPM and key values stay as they are. Project key stays manual: the Cubase scale helper did not match the stored keys. |
| ✅ | **2. A/B measurements** | Loudness, LRA and short-term loudness are stored. A/B shows the raw difference and the sample-peak difference after matching loudness. Spectrum curves stay a tone comparison. |
| ✅ | **3. Catalogue retrieval** | Questions that do not share tag words still shortlist owned plug-ins, using concept tags and cached meaning matches on top of the keyword shortlist. |
| ✅ | **4. Manual search check** | Real questions against the imported PDFs now retrieve the Cubase, ELEFLOW and mastering pages that answer them. Search ranks by meaning and by the distinctive words in the question. |
| ✅ | **5. Analyse bounce jobs** | One analysis runs at a time. Files longer than 20 minutes, or larger than 800 MB, are refused. An interrupted job is marked so the Audio tab does not keep waiting. |
| ✅ | **6. LAN hardening** | Web fetches connect to the checked address. Desktop open and reveal only use known paths. Path APIs that read this PC are limited to this PC. |

---

## Phase 6 — Producer assistant (local LLM + plug-in manuals RAG)  🚧 in progress

Started in parallel with remaining Phase 5 Cubase polish — finish that Cubase row above as well.

An optional chat that answers from **manuals you attach to plug-ins** and your catalogue, using a local model via an OpenAI-compatible API (Unsloth). Target: 12 GB VRAM → 7–8B quantised chat model; embeddings on CPU. **No separate docs drop-folder** — manuals live on the plug-in (Cubase/general manuals can be a later “studio manuals” entry using the same storage).

| | Feature | Notes |
|---|---------|-------|
| ✅ | **Chat server setting** | Settings → Assistant: several chat servers (local OpenAI-compatible, OpenAI, Anthropic native Messages API, OpenRouter, Groq, or custom), each with URL, chat model and key. Embeddings stay on one chosen server. Enable toggle, connection test. Off until configured. |
| ✅ | **Manuals on plug-ins** | Attach PDF(s) in the plug-in drawer; stored under `uploads/manuals/`. Chunk + page numbers; embeddings via the assistant `/v1/embeddings` into SQLite. Optional `pypdf` (`requirements-assistant.txt`). |
| ✅ | **Ask this plug-in** | Box in the plug-in drawer; answers only from that plug-in’s manuals, with citations (manual + page). Requires assistant enabled + at least one ready manual. |
| ✅ | **Producer chat** | Sidebar **Producer chat** (`/chat`): full-page ChatGPT-style UI; catalogue + optional track context + manuals RAG; citations when manuals hit. Track context is a toolbar search field with live filter. **New chat** sits beside it. Model picker lists local/cloud servers, each with a submenu of that server’s models. Audio tab **Ask** opens chat on that track/version. Shortcut: `g` then `j`. Replies stream as the model writes. Current thread kept in sessionStorage and sent back for follow-ups. **New chat** clears it. Oldest turns drop only when the history size cap is hit. |
| ✅ | **Studio manuals** | Settings → Assistant: attach PDFs or watch a docs folder (recursive). Category from subfolder names (`Cubase` / `Mastering` / …); retag in the list. Auto re-scan ~5 min when watch is on. Producer chat uses these + plug-in manuals. |
| — | ~~**Save the answer**~~ | Parked: replies can already be copied into comments, presets or notes by hand. Revisit only if copy-paste gets tedious. |
| ⬜ | **Chat threads (optional)** | Named / dated past chats you can reopen — only if New chat + the current thread isn’t enough; keep light (local list, not a full ChatGPT sidebar). |
| ✅ | **Grounding rules** | Cite manuals only when they apply. Bounce/mix questions use LUFS/peak/width/spectrum from the track; say when advice is general. Chat cannot hear audio. |
| ✅ | **Catalogue retrieval** | Producer chat answers collection questions from the plug-ins you own. Retrieve a shortlist from function tags, descriptions, notes, favourites, ratings and usage history, then attach matching manual pages for those candidates. Combine sources for questions such as “which of my instruments suit evolving atmospheric textures?”. Cite whether a suggestion comes from a tag, description, usage or manual. If the catalogue and manuals do not show a capability, say so. Do not recommend plug-ins that are not in the catalogue. Keep the catalogue screens as they are. Mix and bounce questions stay on the measured track numbers. |
| ✅ | **Web search (optional)** | Settings → Assistant: **Allow Producer chat to search the public web**. Off by default. Public addresses only (same SSRF rules as vendor-page fetch). Citations include the page URL. Ask this plug-in stays manuals-only. |
| ⬜ | **Fine-tune (later)** | Unsloth for style / tool use, not for memorising manuals. |

---

## Known limitations

- **Loudness** uses the exact BS.1770-4 filters and gating and passes the standard's reference values and the EBU Tech 3341 test signals (`/static/selftest/loudness.html`). It also stores max short-term loudness and LRA. It does not measure **true peak** (only sample peak). Older readings are re-measured automatically when the track is opened.
- **Audio formats** the waveform and loudness can read depend on the browser's decoder (mp3, wav, m4a, ogg are safe; some AIFF/FLAC files may play but not analyse).
- **Cubase "last saved"** can only be read automatically if the `.cpr` path is visible to the server. Otherwise pick the file in the browser (which reads its modified date) or type the date. The desktop app (Phase 5) removes this limitation.
- **Backups are full copies** of the database and portal copies (about the size of frozen or dropped audio). Linked versions stay in their original folders, so a backup does not contain those WAVs.
