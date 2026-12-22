# Studio Portal

A self-hosted web app (Python / Flask) to help with music production. It has a
side menu of modules, a dark UI themed, and everything is stored locally in SQLite.

**Version** is shown in the sidebar and under Settings → About. Release notes:
[`VERSION.md`](VERSION.md) (Features / Changes / Bugs). The number lives in
`app/version.py`.

| Module | What it does |
|--------|--------------|
| **Projects & Tracks** | Kanban board for albums / EPs / singles and the tracks inside them. Drag cards between stages (Idea → Recording → Mix → Master → Complete). |
| **Plug-in Catalogue** | A searchable "card catalogue" of every VST / VSTi in Cubase, with images, notes, ratings, function tags, collections, usage history, licences and housekeeping reports. |
| **Settings** | Themes, board stages, Cubase import, network bind, automatic backups, recycle bin, export. |

---

## Features

### Projects & Tracks
- Projects (Album, EP, Single, Collection, Other) listed in the side menu with done/total progress, **artwork**, **release date** and **UPC**.
- **Archive** finished projects: they leave the side menu and "All tracks" (and live under *Archived*), and can be restored any time.
- Board columns ("stages") are created, renamed, recoloured and reordered in **Settings → Project stages**.
  The **last** stage counts as "complete" for project progress.
- Drag and drop track cards between columns and within a column ([SortableJS](https://sortablejs.github.io/Sortable/)); order is saved.
- **Calendar view** (toggle next to the search box): month grid of due dates, drag a track to another day to reschedule, *Overdue* and *Unscheduled* lists, overdue badge in the header.
- Search tracks on the board (press `/` to focus the search box).

The track editor is tabbed:

| Tab | What's in it |
|-----|--------------|
| **Details** | Title, artist, project, stage, BPM, key, genre, due date, notes, and the **Cubase project** link (file path + "last saved" date). Genre is a dropdown, with Other for a custom name. If BPM is empty and the `.cpr` is readable, the project tempo is filled in. An existing BPM or key is left alone. |
| **Audio** | Several **versions** per track ("Mix v1", "Mix v2", "Master"). In the desktop app, **drop** or **browse** links the original bounce on disk so the WAV is not duplicated. **Freeze** copies a linked version into the portal, and turning Freeze off removes that copy if the original is still there. A version that was copied earlier shows **Link original**; choose the bounce on disk, then Freeze can be turned off. Browser upload copies the file. Waveform with click-to-seek, drag-to-**loop**, **timestamped comments** ("snare too loud at 1:24", tick off when fixed), **A/B compare** two versions in sync with optional loudness matching, and a measured B−A comparison when both have been analysed, and a loudness readout (integrated LUFS to ITU-R BS.1770-4, sample peak, length). Optional **Analyse bounce** (3- and 7-band spectrum, stereo width and correlation, clip count, estimated BPM/key, timed sections, and a compact spectrum on each section — `pip install -r requirements-analyse.txt`). One analysis runs at a time. Files longer than 20 minutes are refused. Re-run it on older versions to fill the extra stats, including the spectrum curve and section spectra. The Audio tab keeps the loudness line visible; **More** opens bounce stats, the section list and the spectrum curve, and A/B overlays both versions. Click a section to seek. Space plays and pauses; `A` / `B` flip between compared versions. **Ask** opens Producer chat with this track and the version you are viewing, or with both versions when A/B is on. |
| **Checklist** | To-dos with progress, plus **templates** (Recording, Mix, Master, Artwork, Metadata & release). Apply one in a click, or save the current list as a new template. |
| **Credits** | Name, role and **split %** per person (with a running total), **ISRC** with format checking, and "copy credits as text". |
| **Time** | **Start/stop timer** (keeps running if you close the window or reload; shown live in the top bar on every page), manual time entries, per-track totals. |

Cards show audio versions, open comments, logged time, a running-timer dot and how long ago the Cubase project was saved. Linked `.cpr` files are checked in the background, so the last-saved date updates after Cubase saves.

### Plug-in Catalogue
- Import Cubase's **Plug-in report.txt** (Settings → Plug-in catalogue). The report entries become ~900 unique plug-ins (907 here): VST2/VST3 duplicates and Waves Mono/Stereo variants are merged.
- Search by name, vendor, category, tag, description or notes. Searching `compressor` finds `CLA-76`, `Pro-C 2` and `Comp FET-76` because of **function tags**.
- Filter by Effect / Instrument, working / failed, favourites, has images, function, Cubase category, vendor and format. Counts update as you filter.
- Group by vendor, function, Cubase category or type, with **Collapse all / Expand all**. Switch between card and list views.
- Detail drawer: screenshots (drop, browse or **paste** from the clipboard, click to enlarge, set cover), rating, favourite, **Working in Cubase** switch (flag plug-ins that fail to load), tags, categories, description, notes, website.
- Re-importing a report only refreshes version / path / formats. Your tags, notes, ratings and images are never overwritten.

**Phase 2 additions**
- **Bulk image import**: *Import images* in the toolbar. Drop or choose a pile of screenshots (or a whole folder); they are matched to plug-ins by file name (`FabFilter Pro-Q 3.png`, `ProQ3 (2).png`, `Screenshot 2026-01-02 Valhalla VintageVerb.png`…). Review the matches (green = sure, amber = check, red = no match; you can retype any match), then press Import. Nothing is saved before that.
- **Collections**: ordered, hand-picked lists ("Vocal chain", "Mastering essentials") with a note per plug-in, drag to reorder, copy as text. They appear in the sidebar and as a filter in the catalogue. Add a plug-in from its drawer or from the collection page.
- **Usage log**: record which plug-ins you used on a track, from the track editor's **Plug-ins** tab or from a plug-in's *Used on tracks* section. Cards show `♪ n`; filter *Used / Never used*, or sort by *Most used* / *Recently used*.
- **Failed plug-ins**: switching a plug-in to "failed" lets you write what goes wrong and records the date. *Reports → Failed* lists them with notes, **Copy list** and **Export CSV**, plus anything Cubase itself blocklisted in your last imported report.
- **Duplicate finder** (*Reports → Duplicates*): *Same job* compares every plug-in with a given function tag (e.g. all 49 compressors), most-used first, with **Keep / Retire** buttons. *Look-alikes* finds plug-ins with the same or near-identical names (re-installs, old versions). `/plugins/?review=retire` lists everything marked Retire.
- **Presets & notes**: save favourite settings per plug-in ("Vocal air: +3 dB at 12 kHz"). Preset names are searchable from the catalogue search box.
- **Licence tracking**: type, where bought, price, purchase date, renewal / update date, serial and notes under *Licence & purchase* in the drawer. *Reports → Licences* shows totals and renewals due in the next 60 days (also flagged on the Home page) and exports CSV. Serial numbers are stored encrypted (Windows DPAPI) and are not in the bulk plug-in list or any export. They are only loaded when you open that plug-in.
- **Fetch details**: *Fetch details* beside the Website field reads that page's description and preview image. You choose what to use; the description fills the form (press Save to keep it) and the image is added to the gallery. The server will only fetch public web addresses.
- **Re-import diff**: *Settings → Plug-in catalogue → Preview changes* shows what a new report would add, change or no longer contain before anything is saved. Plug-ins that disappear are flagged **Missing** (never deleted, so your notes and images survive an uninstall and reinstall). Each import is logged under *Reports → Imports*.

### Platform features (Phase 3)
- **Search everything**: `Ctrl+K` (or the *Search* button in the top bar) searches projects, tracks, plug-ins (including preset names) and collections at once, plus quick links to every page. Arrow keys + Enter.
- **Keyboard shortcuts**: press `?` for the list. `g` then `h/p/c/l/r/a/s` jumps to Home / Projects / Catalogue / Collections / Reports / Activity / Settings; `n` starts a new track, plug-in or collection on the page you are on; `/` filters the board or catalogue.
- **Undo for deletes**: deleting a track, project, plug-in, collection, audio version, preset, time entry or checklist template shows an **Undo** toast (or `Ctrl+Z`). Deleted items, including their audio files and images, are kept in a recycle bin for **14 days** (*Settings → Backup & export → Recently deleted*) where they can be restored or removed for good.
- **Activity log**: *Activity* in the side menu shows what changed and when (tracks created / moved between stages / deleted, audio uploaded, time logged, plug-ins added or marked failed, imports, backups, restores), grouped by day and filterable. Kept for a year.
- **Automatic backups**: a background thread inside the app makes a full backup on a schedule (default: every day at 03:00, keep the last 7). If the app was off at the scheduled time it catches up on the next start. Choose daily / weekly, the hour, how many to keep and an optional folder (another drive, a synced folder). *Back up now* is there too. A backup includes portal copies of audio, so frozen or dropped versions still add to its size. Linked originals stay in their own folders and are not inside the zip.
- **Export**: plug-ins, tracks or everything as CSV / JSON (serial numbers are never exported), and a **printable plug-in catalogue** (by vendor, by function, a single collection; optional notes) that you can print or save as PDF from the browser.

### Settings
- **Appearance**: six theme presets (Session Flow, Midnight Blue, Graphite, Studio Amber, Forest, Daylight), per-colour overrides, corner radius, text size and density, with live preview. Everything is a CSS variable, so the UI can be re-themed without editing CSS.
- **Project stages**: add, rename, recolour, drag to reorder, delete.
- **Checklist templates**: edit the reusable checklists (one item per line).
- **Plug-in catalogue**: import a Cubase report (with a preview of the changes), rebuild auto-tags. After a path-based import, **Re-import last report** previews that same file again. Nothing is applied until you confirm.
- **Network**: who can open the portal. Default is this PC only; optional LAN bind so a phone on the same network can use it (no login).
- **Backup & export**: automatic backups, recently deleted items, export, manual download / restore of a zip of the database plus all uploaded images and audio.

---

## Quick start

Requires Python 3.10+.

```bash
cd /opt/artist-project-mngt
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python run.py
```

Then open <http://localhost:5055> (or `http://<server-ip>:5055` from another machine on your network).

### Desktop window (Windows)

```
pip install -r requirements-desktop.txt
python desktop.py            # or pythonw desktop.py for no console window
```

Same app and data in a native WebView2 window (port 5056, localhost only). In this mode you get native file/folder
dialogs for Cubase `.cpr` paths, audio versions, Cubase plug-in reports, backup folders and screenshot folders, plus **Open in Cubase**
and **Show in Explorer**. Window size and position are remembered between launches. Closing the window hides it to the
**system tray** (Quit from the tray menu exits). The tray menu can also open the UI in a browser and toggle
**Start with Windows**. A second launch is refused so the backup scheduler only runs once. Data folder: `./instance` if
it exists, else `%APPDATA%\StudioPortal` (`STUDIO_INSTANCE` overrides). On first empty data dir you can import an old
`instance/` folder. `STUDIO_DEBUG=1` opens the developer tools.

### Producer assistant (optional)

Settings → Assistant can keep several chat servers: a local LLM (e.g. Unsloth) and/or a cloud API (OpenAI, Anthropic, OpenRouter, Groq, or any custom `/v1` URL). Anthropic uses Claude’s native Messages API. Unsloth needs an API key from its Settings → API page (`sk-unsloth-…`); cloud servers need their own key. Add a server, Save, then Test. Manuals stay indexed on the embeddings server you choose, so switching chat models does not re-index. Producer chat has a model picker: each server opens a submenu of that server’s models. A cloud chat sends the question and retrieved context to that provider. Plug-in drawers can **attach PDF manuals** and **Ask this plug-in** (answers with page citations). **Producer chat** can optionally search the public web (off until you tick it in Settings → Assistant); fetches stay on public addresses only, keeps pages that match the question, and answers cite the pages they used. Pick a track with the **Track context** field in the chat toolbar, or use **Ask** on the Audio tab. Catalogue questions shortlist plug-ins you own from tags, descriptions, notes, favourites, usage and meaning, then prefer manuals for those candidates. Follow-up questions use the current conversation; **New chat** clears it. Needs:

```
pip install -r requirements-assistant.txt
```

(`pypdf` for text extraction; embeddings/chat use the server from Settings.)

#### Compile a Windows `.exe` (PyInstaller)

You need a working venv with the app already able to run (`python desktop.py`). From the project root in PowerShell:

```
# 1. Activate the venv (if it isn't already)
.\.venv\Scripts\activate

# 2. Install desktop + build tools (Flask, pywebview, Pillow, pystray, PyInstaller)
pip install -r requirements-build.txt

# 3. Build (uses build-desktop.ps1)
.\build-desktop.ps1
```

What that does:

- Runs **PyInstaller** in **onedir** mode (a folder of files, not a single huge exe — faster start, easier debugging)
- Entry point: `desktop.py`
- Bundles `app/templates`, `app/static`, `app/schema.sql`, and `assets/studio-portal.ico`
- Sets the executable icon from `assets/studio-portal.ico`
- Writes under `dist\` and `build\` (both git-ignored)

**Output:** `dist\StudioPortal\StudioPortal.exe`

Double-click that exe (or pin a shortcut to the taskbar). First run stores data in `%APPDATA%\StudioPortal` unless
`STUDIO_INSTANCE` is set. To point it at your existing project `instance\` folder:

```
$env:STUDIO_INSTANCE="C:\python_scripts\studio_portal\instance"
.\dist\StudioPortal\StudioPortal.exe
```

**Requirements on the PC that runs the exe:** Windows 10/11 with **WebView2** (Edge). That is already on most machines;
if the window is blank, install the [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/).

**Rebuild** after code or asset changes by running `.\build-desktop.ps1` again (`--clean` wipes the previous build).

To build by hand without the script:

```
python -m PyInstaller --noconfirm --clean --windowed --name StudioPortal `
  --icon assets\studio-portal.ico --paths . `
  --add-data "app\templates;app\templates" `
  --add-data "app\static;app\static" `
  --add-data "app\schema.sql;app" `
  --add-data "assets\studio-portal.ico;assets" `
  --collect-all webview --collect-all pystray `
  desktop.py
```

(`;` in `--add-data` is the Windows separator; on other OSes PyInstaller uses `:`.)

#### Background HTTP (no window)

Use this when you want the portal in a normal browser without the desktop window. **Do not run this at the same time as
`desktop.py`** — both would start the backup scheduler.

```
# localhost only (default)
$env:FLASK_DEBUG="0"
pythonw run.py
```

Opens on http://127.0.0.1:5055. To start it at logon without a console window, Task Scheduler → Create Basic Task →
trigger **At log on** → action **Start a program**:

| Field | Value |
|-------|--------|
| Program | `C:\python_scripts\studio_portal\.venv\Scripts\pythonw.exe` |
| Arguments | `run.py` |
| Start in | `C:\python_scripts\studio_portal` |

Set the task’s environment (or a tiny `run-hidden.cmd`) so `FLASK_DEBUG=0`. For a phone on the same network, use
**Settings → Network** (restart required) or set `HOST=0.0.0.0`. There is still no login — see [Security](#security).

> There is no login. Only expose it on a trusted network (see [Security](#security)).

### First-time data
1. Open **Settings → Plug-in catalogue**, choose your Cubase `Plug-in report.txt` and click **Import report**.
2. Open **Settings → Project stages** if you want different board columns.
3. Create a project from the side menu (**New project**) and add tracks to the board.

Command-line import is also available:

```bash
flask --app run import-plugins "ideas/Plug-in report.txt"
```

---

## Running as a service (systemd, user level)

The app runs as a systemd **user** service so it starts on boot and restarts on failure.

Unit file: `~/.config/systemd/user/studio-portal.service`

```ini
[Unit]
Description=Studio Portal (music project + plug-in catalogue)
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/artist-project-mngt
Environment=HOST=0.0.0.0
Environment=PORT=5055
Environment=FLASK_DEBUG=0
ExecStart=/opt/artist-project-mngt/.venv/bin/python /opt/artist-project-mngt/run.py
Restart=on-failure
RestartSec=3
StandardOutput=append:/opt/artist-project-mngt/logs/service.log
StandardError=append:/opt/artist-project-mngt/logs/service.log

[Install]
WantedBy=default.target
```

Everyday commands:

```bash
systemctl --user restart studio-portal    # after changing Python code
systemctl --user status  studio-portal
systemctl --user stop    studio-portal
systemctl --user start   studio-portal

journalctl --user -u studio-portal -f     # live logs
tail -f /opt/artist-project-mngt/logs/service.log
```

- **CSS / JS / HTML changes** only need a browser hard-refresh (`Ctrl+Shift+R`); Python changes need a service restart.
- `loginctl enable-linger <user>` is enabled so the service survives logout and reboot.
- Don't also run `python run.py` by hand while the service is running; they'll fight over the port.
- If a firewall (ufw) is on, allow the port from your LAN only:
  `sudo ufw allow from 192.168.0.0/24 to any port 5055 proto tcp`

---

## Configuration

Environment variables (all optional):

| Variable | Default | Purpose |
|----------|---------|---------|
| `HOST` | unset | Listen address override. If unset, Settings → Network (default `127.0.0.1`). Use `0.0.0.0` for all interfaces. |
| `PORT` | `5055` | Port. (5000 is used by `webftp` on this machine.) |
| `FLASK_DEBUG` | `1` via `run.py`, `0` in the service | Debug mode / auto-reload. |
| `STUDIO_INSTANCE` | `<project>/instance` | Folder holding the database and uploads. |
| `SECRET_KEY` | generated in the data folder | Flask secret key. If unset, a random key is stored as `secret_key` in the data folder. |
| `STUDIO_NO_SCHEDULER` | unset | Set to `1` to stop the background backup thread (used by the tests). |

---

## Where your data lives

Everything is under the instance folder (`instance/` by default):

```
instance/
├── studio.db              # SQLite: projects, tracks, stages, plug-ins, settings
├── uploads/
│   ├── plugins/           # plug-in screenshots
│   ├── tracks/            # frozen or dropped audio copies; linked versions stay in their original folders
│   └── covers/            # project artwork
├── trash/                 # recycle bin: files of recently deleted items (14 days)
└── backups/
    ├── auto/              # scheduled backups (auto-YYYYMMDD-HHMMSS.zip), or the folder you chose
    └── *.db / restore-*   # safety copies made before a restore or an upgrade
```

Changes are written to disk immediately. Restarting the app or service does not lose anything.

> **Gotcha:** if you start the app with a different `STUDIO_INSTANCE`, you will see a different (possibly empty) database. Your data is not gone, you're just looking at another folder.

### Backup and restore
- **Automatic**: see *Automatic backups* above (Settings → Backup & export).
- **Settings → Backup & export → Download backup** gives a zip of `studio.db` plus `uploads/`. Keep a copy off this machine now and then.
- **Restore** replaces the current data from such a zip. A safety copy of the previous database and uploads is saved to `instance/backups/` first. Reload the page afterwards.

Manual backup alternative (with the service stopped):

```bash
cp -a instance instance-backup-$(date +%F)
```

---

## Project layout

```
artist-project-mngt/
├── run.py                       # entry point (host/port/debug from env)
├── requirements.txt
├── ideas/                       # reference material (Cubase report, Session Flow screenshot)
├── tests/                       # automated tests (python -m unittest discover -s tests -t .)
├── instance/                    # runtime data (database + uploads) — not source code
├── logs/service.log
└── app/
    ├── __init__.py              # app factory, blueprints, `import-plugins` CLI command
    ├── db.py                    # SQLite helpers, additive column migrations
    ├── schema.sql               # tables
    ├── themes.py                # theme presets + validation → CSS variables
    ├── blueprints/
    │   ├── core.py              # home, settings, appearance API, backup/restore API
    │   ├── projects.py          # board, stages, projects, tracks, audio versions, comments, time, templates
    │   ├── plugins.py           # catalogue page + plug-in / image / import APIs
    │   ├── plugin_tools.py      # collections, usage log, presets, bulk-image matching, website fetch, reports
    │   └── system.py            # activity log, undo / recycle bin, auto-backup settings, global search, export, print view
    ├── services/
    │   ├── cubase.py            # report parser, import diff, auto-tagger
    │   ├── matching.py          # file name → plug-in matching for bulk image import
    │   ├── webfetch.py          # safe (public addresses only) page / image fetching
    │   ├── backup.py            # zip backup / restore
    │   ├── autobackup.py        # scheduler thread, retention
    │   ├── trash.py             # soft delete + restore (recycle bin)
    │   └── activity.py          # activity log helper
    ├── templates/               # Jinja templates (base layout, board, catalogue, settings)
    └── static/
        ├── css/                 # app.css (theme-driven), board.css, plugins.css
        ├── js/                  # common.js, timer.js, board.js, track-modal.js, audio-panel.js, plugins.js, plugin-extras.js, plugin-bulk.js, collections.js, reports.js,
        │                        #   loudness.js (BS.1770 meter), palette.js (Ctrl+K), shortcuts.js, activity.js
        ├── selftest/loudness.html  # open in a browser: checks the loudness meter against reference values, settings.js
        └── vendor/Sortable.min.js
```

Stack: Flask, SQLite (standard library `sqlite3`), vanilla JavaScript, SortableJS. No build step.

### Database changes
New columns are added automatically at start-up (`_MIGRATIONS` in `app/db.py`), so existing databases upgrade in place when the app restarts.

---

## API overview

All JSON, no auth.

| Area | Endpoints |
|------|-----------|
| Board | `GET /api/board?project_id=` |
| Stages | `GET/POST /api/stages`, `PUT/DELETE /api/stages/<id>`, `POST /api/stages/reorder` |
| Projects | `POST /api/projects`, `PUT/DELETE /api/projects/<id>`, `POST/DELETE /api/projects/<id>/cover` |
| Tracks | `GET/PUT/DELETE /api/tracks/<id>`, `POST /api/tracks`, `POST /api/tracks/reorder` |
| Audio versions | `POST /api/tracks/<id>/versions` (copy), `POST /api/tracks/<id>/versions/from-paths` (link), `PUT /api/versions/<id>/link`, `PUT /api/versions/<id>/freeze`, `PUT/DELETE /api/versions/<id>` (played from `/media/versions/<id>`) |
| Comments | `POST /api/tracks/<id>/comments`, `PUT/DELETE /api/comments/<id>` |
| Time tracking | `GET /api/timer`, `POST /api/tracks/<id>/timer/start`, `POST /api/timer/stop`, `POST /api/tracks/<id>/time`, `DELETE /api/time/<id>` |
| Checklist templates | `GET/POST /api/templates`, `PUT/DELETE /api/templates/<id>` |
| Plug-ins | `GET/POST /api/plugins`, `PUT/DELETE /api/plugins/<id>` |
| Plug-in images | `POST /api/plugins/<id>/images`, `DELETE /api/plugin-images/<id>`, `POST /api/plugin-images/<id>/cover` |
| Plug-in tools | `POST /api/plugins/import?mode=preview\|apply` (report file), `GET /api/import-log`, `POST /api/plugins/retag`, `GET /api/plugins/names`, `GET /api/tracks-lite` |
| Collections | `GET/POST /api/collections`, `GET/PUT/DELETE /api/collections/<id>`, `POST /api/collections/<id>/plugins`, `PUT/DELETE /api/collections/<id>/plugins/<plugin_id>`, `POST /api/collections/<id>/reorder` |
| Usage | `GET /api/plugins/<id>/usage`, `GET /api/tracks/<id>/plugins`, `POST /api/usage`, `PUT/DELETE /api/usage/<id>` |
| Presets | `GET/POST /api/plugins/<id>/presets`, `PUT/DELETE /api/presets/<id>` |
| Bulk images & fetch | `POST /api/plugins/match-images`, `POST /api/plugins/<id>/fetch-info`, `POST /api/plugins/<id>/fetch-image`, `GET /api/plugins/<id>/serial` |
| Reports | `GET /api/reports/failed[.csv]`, `/duplicates?tag=`, `/lookalikes`, `/usage`, `/licences[.csv]` |
| Appearance | `GET/PUT/DELETE /api/appearance` |
| Backup | `GET /api/backup`, `POST /api/backup/restore` |
| Auto backups | `GET/PUT /api/backup/auto`, `POST /api/backup/auto/run`, `GET/DELETE /api/backup/auto/<name>` |
| Undo | `GET /api/trash`, `POST /api/undo/<id>`, `DELETE /api/trash/<id>` (every delete answers with `undo: {id, label, kind}`) |
| Activity, search | `GET /api/activity?kind=&before=&limit=`, `GET /api/search?q=` |
| Export | `GET /api/export/plugins.json\|csv`, `tracks.json\|csv`, `everything.json`; printable list at `/plugins/print` |

---

## How plug-in tagging works

Cubase's categories are broad ("Dynamics" covers compressors, limiters, gates and de-essers). On import each
plug-in gets **function tags** from three sources:

1. the Cubase category (e.g. Dynamics → `dynamics`)
2. a table of well-known products with opaque names (e.g. `Decapitator` → `distortion`, `saturation`)
3. keyword rules on the name (e.g. `comp`, `limit`, `verb`, `eq`)

These are only a starting point. Edit tags per plug-in in the detail drawer. **Settings → Rebuild auto-tags**
refreshes the automatic tags across the whole catalogue and keeps any custom tags you wrote. To teach the tagger
new products, edit `KNOWN_PRODUCTS` / `NAME_RULES` in `app/services/cubase.py`.

---

## Troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| `Port 5000 is in use` | Something else (`webftp`) owns 5000. This app defaults to 5055. |
| `Address already in use` on 5055 | The service is already running. Use `systemctl --user restart studio-portal` instead of `python run.py`. |
| Browser can't connect from another PC | Firewall. Allow the port from your LAN (see service section). |
| Data "disappeared" | You started the app with a different `STUDIO_INSTANCE` (or none) and are looking at another database. |
| Python change has no effect | Restart the service. Static files only need a hard-refresh. |
| Old CSS / JS after an update | Hard-refresh with `Ctrl+Shift+R`. |
| LUFS looks different from before | Loudness is now measured with the exact BS.1770-4 filters. Older readings are re-measured automatically the next time a track's Audio tab is opened. |
| Audio won't play, or no waveform / loudness | Browser can't decode that format (some AIFF / FLAC in some browsers). Use mp3 / wav / m4a. |
| Cubase "last saved" isn't filled in | The `.cpr` path isn't visible to the Linux server. Use *Choose the .cpr file* in the Details tab, or type the date. |

---

## Security

The app has **no authentication** and is intended for a trusted home / studio network.
Default listen address is this PC only. LAN access is opt-in (Settings → Network).
Don't expose the port to the internet. If you need remote access, put it behind a VPN or a reverse proxy with auth.
Uploads are restricted to image / audio file types and stored under random file names.

**Secrets at rest (Windows):** the assistant API key and plug-in licence serials are encrypted with DPAPI for your Windows user. A stolen `studio.db` alone does not yield those values. Restoring a backup on the **same** Windows account works; on another PC or user those fields come back blank until you re-enter them. Other catalogue and project data remains plaintext in the database and backup zip.

---

## Tests

```bash
.venv/bin/python -m unittest discover -s tests -t .
```

Standard library only (no extra packages). Each test uses its own temporary instance folder, so your data is never touched. They cover the Cubase parser and import diff, backup / restore, undo, the activity log, schedule maths, search, export, image matching and the web-fetch safety rules. The loudness meter is verified separately in the browser: open `/static/selftest/loudness.html` (it checks the filter coefficients against the BS.1770-4 tables and the EBU Tech 3341 test cases).

### Loudness
Integrated loudness follows ITU-R BS.1770-4: K-weighting (shelf + high-pass, 64-bit), 400 ms blocks with 75 % overlap, absolute gate −70 LUFS, relative gate −10 LU, whole file. The same pass also stores the loudest 3-second short-term loudness and loudness range (LRA, EBU Tech 3342). Mono is a single channel (it reads about 3 LU lower than the same signal on both speakers), surround weights follow the standard. True-peak is **not** measured; the peak shown is the sample peak. A/B comparison keeps the raw loudness difference and also shows the sample-peak difference after matching loudness.

## Desktop direction

The plan is to wrap this in a Windows desktop app with **pywebview** (see ROADMAP, Phase 5). The code is kept friendly to that: scheduled backups run inside the app (no systemd), data lives in one folder (`STUDIO_INSTANCE`), and there is no login. Features that need the local machine (open a `.cpr` in Cubase, read its last-saved time from the path, native file dialogs) come with that phase. After that, **Phase 6** adds an optional local-LLM producer assistant with manual search (RAG).

## Roadmap

See **[ROADMAP.md](ROADMAP.md)** for what's done and what's planned next.

## Running System in Linux

```text
systemctl --user restart studio-portal   # after code changes
systemctl --user status studio-portal
systemctl --user stop studio-portal
systemctl --user start studio-portal
```
### Logs

```text
journalctl --user -u studio-portal -f
# or
tail -f /opt/artist-project-mngt/logs/service.log
```
