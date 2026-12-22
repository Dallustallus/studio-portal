PRAGMA foreign_keys = ON;

-- ----------------------------------------------------------------- settings
CREATE TABLE IF NOT EXISTS app_settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- ---------------------------------------------------------------- projects
CREATE TABLE IF NOT EXISTS stages (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT    NOT NULL,
    colour    TEXT    NOT NULL DEFAULT '#8a8a90',
    position  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS projects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    artist      TEXT NOT NULL DEFAULT '',
    type        TEXT NOT NULL DEFAULT 'Album',
    colour      TEXT NOT NULL DEFAULT '#c8402f',
    notes       TEXT NOT NULL DEFAULT '',
    archived      INTEGER NOT NULL DEFAULT 0,
    cover_file    TEXT NOT NULL DEFAULT '',     -- stored filename under uploads/covers/
    upc           TEXT NOT NULL DEFAULT '',
    release_date  TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tracks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id   INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    stage_id     INTEGER NOT NULL REFERENCES stages(id) ON DELETE CASCADE,
    position     INTEGER NOT NULL DEFAULT 0,
    title        TEXT NOT NULL,
    artist       TEXT NOT NULL DEFAULT '',
    bpm          INTEGER,
    musical_key  TEXT NOT NULL DEFAULT '',
    genre        TEXT NOT NULL DEFAULT '',
    due_date     TEXT NOT NULL DEFAULT '',
    notes        TEXT NOT NULL DEFAULT '',
    checklist    TEXT NOT NULL DEFAULT '[]',   -- JSON: [{"text": "...", "done": false}]
    audio_file   TEXT NOT NULL DEFAULT '',    -- stored filename under uploads/tracks/
    audio_name   TEXT NOT NULL DEFAULT '',    -- (legacy: single preview, migrated into track_audio)
    isrc            TEXT NOT NULL DEFAULT '',
    credits         TEXT NOT NULL DEFAULT '[]',  -- JSON: [{"name","role","split"}]
    cubase_path     TEXT NOT NULL DEFAULT '',
    cubase_modified TEXT NOT NULL DEFAULT '',    -- YYYY-MM-DD
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_tracks_stage   ON tracks(stage_id, position);
CREATE INDEX IF NOT EXISTS idx_tracks_project ON tracks(project_id);

-- Several audio files ("versions") per track.
-- Loudness (LUFS / sample peak) is measured in the browser; optional "Analyse bounce"
-- (librosa) adds spectral balance, 7-band shares, stereo width/correlation, clips, estimated BPM/key,
-- and timed sections so a review can follow how the mix develops.
CREATE TABLE IF NOT EXISTS track_audio (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id       INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    label          TEXT NOT NULL DEFAULT '',
    filename       TEXT NOT NULL DEFAULT '',  -- stored name under uploads/tracks/; empty when only linked
    original_name  TEXT NOT NULL DEFAULT '',
    source_path    TEXT NOT NULL DEFAULT '',  -- original file on disk; empty when the version is only a portal copy
    source_mtime   REAL NOT NULL DEFAULT 0,
    source_size    INTEGER NOT NULL DEFAULT 0,
    size           INTEGER NOT NULL DEFAULT 0,
    duration       REAL,
    lufs           REAL,
    peak_db        REAL,
    short_term_max REAL,                      -- max short-term loudness (3 s), LUFS
    lra            REAL,                      -- loudness range, EBU Tech 3342, LU
    analysis_ver   INTEGER NOT NULL DEFAULT 0, -- which loudness method produced lufs (see ANALYSIS_VERSION)
    peaks          TEXT NOT NULL DEFAULT '[]', -- JSON list of 0..1 values for the waveform
    stereo_width   REAL,                      -- 0..1 from Analyse bounce (null if not run)
    spectral_json  TEXT NOT NULL DEFAULT '', -- JSON {low,mid,high} energy % 
    bands_json     TEXT NOT NULL DEFAULT '', -- JSON 7-band energy % from Analyse bounce
    curve_json     TEXT NOT NULL DEFAULT '', -- JSON log-spectrum {fmin,fmax,db[]} from Analyse bounce
    sections_json  TEXT NOT NULL DEFAULT '', -- JSON list of timed bounce sections, each with a compact spectrum curve
    stereo_corr    REAL,                      -- Pearson L/R correlation, -1..1
    clip_count     INTEGER,                   -- samples at/near 0 dBFS
    clip_pct       REAL,                      -- clip_count as % of all samples
    est_bpm        REAL,
    est_key        TEXT NOT NULL DEFAULT '',
    bounce_status  TEXT NOT NULL DEFAULT '', -- '' | pending | ready | error
    bounce_error   TEXT NOT NULL DEFAULT '',
    bounce_progress TEXT NOT NULL DEFAULT '', -- stage label while pending
    bounce_pct     INTEGER NOT NULL DEFAULT 0, -- 0..100 while pending
    bounce_analysed_at TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_audio_track ON track_audio(track_id, id);

-- Timestamped feedback on a version ("snare too loud at 1:24").
CREATE TABLE IF NOT EXISTS track_comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id    INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    audio_id    INTEGER REFERENCES track_audio(id) ON DELETE CASCADE,
    at_seconds  REAL NOT NULL DEFAULT 0,
    text        TEXT NOT NULL,
    done        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_comments_track ON track_comments(track_id, audio_id);

-- Time tracking. A row with ended_at IS NULL is the running timer.
CREATE TABLE IF NOT EXISTS time_entries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id    INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    started_at  TEXT NOT NULL,                -- ISO-8601 UTC
    ended_at    TEXT,
    seconds     INTEGER NOT NULL DEFAULT 0,
    note        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_time_track ON time_entries(track_id);

-- Reusable checklists (Mix, Master, Artwork, Release ...)
CREATE TABLE IF NOT EXISTS checklist_templates (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    items     TEXT NOT NULL DEFAULT '[]',     -- JSON list of strings
    position  INTEGER NOT NULL DEFAULT 0
);

-- ----------------------------------------------------------------- plug-ins
CREATE TABLE IF NOT EXISTS plugins (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    vendor       TEXT NOT NULL DEFAULT '',
    kind         TEXT NOT NULL DEFAULT 'Effect',      -- Effect | Instrument | Other
    categories   TEXT NOT NULL DEFAULT '[]',          -- JSON list (from Cubase)
    tags         TEXT NOT NULL DEFAULT '[]',          -- JSON list (function tags: compressor, eq ...)
    formats      TEXT NOT NULL DEFAULT '[]',          -- JSON list: VST3 / VST2
    channels     TEXT NOT NULL DEFAULT '[]',          -- JSON list: Mono / Stereo variants
    version      TEXT NOT NULL DEFAULT '',
    path         TEXT NOT NULL DEFAULT '',
    website      TEXT NOT NULL DEFAULT '',
    description  TEXT NOT NULL DEFAULT '',
    notes        TEXT NOT NULL DEFAULT '',
    rating       INTEGER NOT NULL DEFAULT 0,
    favourite    INTEGER NOT NULL DEFAULT 0,
    enabled      INTEGER NOT NULL DEFAULT 1,          -- 0 = failed / not working in Cubase
    fail_note    TEXT NOT NULL DEFAULT '',            -- what goes wrong when it is marked failed
    failed_at    TEXT NOT NULL DEFAULT '',            -- YYYY-MM-DD it was marked failed
    keep_status  TEXT NOT NULL DEFAULT '',            -- '' | keep | retire  (duplicate review)
    missing      INTEGER NOT NULL DEFAULT 0,          -- 1 = not in the latest Cubase report
    licence_type     TEXT NOT NULL DEFAULT '',        -- Owned | Subscription | Free | Bundle | Trial
    licence_serial   TEXT NOT NULL DEFAULT '',
    licence_source   TEXT NOT NULL DEFAULT '',        -- where it was bought
    licence_price    REAL,
    licence_currency TEXT NOT NULL DEFAULT '£',
    licence_date     TEXT NOT NULL DEFAULT '',        -- purchase date
    licence_renewal  TEXT NOT NULL DEFAULT '',        -- update / renewal reminder date
    licence_notes    TEXT NOT NULL DEFAULT '',
    source       TEXT NOT NULL DEFAULT 'manual',      -- cubase | manual
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (name COLLATE NOCASE, vendor COLLATE NOCASE)
);
CREATE INDEX IF NOT EXISTS idx_plugins_vendor ON plugins(vendor);

CREATE TABLE IF NOT EXISTS plugin_images (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    plugin_id  INTEGER NOT NULL REFERENCES plugins(id) ON DELETE CASCADE,
    filename   TEXT NOT NULL,
    position   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_plugin_images ON plugin_images(plugin_id, position);

-- Hand-picked, ordered lists of plug-ins ("Vocal chain", "Mastering essentials" ...)
CREATE TABLE IF NOT EXISTS collections (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    position     INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS collection_plugins (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    collection_id  INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    plugin_id      INTEGER NOT NULL REFERENCES plugins(id) ON DELETE CASCADE,
    position       INTEGER NOT NULL DEFAULT 0,
    note           TEXT NOT NULL DEFAULT '',
    UNIQUE (collection_id, plugin_id)
);
CREATE INDEX IF NOT EXISTS idx_cp_collection ON collection_plugins(collection_id, position);

-- Which plug-ins were used on which track
CREATE TABLE IF NOT EXISTS plugin_usage (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    plugin_id   INTEGER NOT NULL REFERENCES plugins(id) ON DELETE CASCADE,
    track_id    INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (plugin_id, track_id)
);
CREATE INDEX IF NOT EXISTS idx_usage_track ON plugin_usage(track_id);

-- Favourite settings per plug-in ("vocal air boost")
CREATE TABLE IF NOT EXISTS plugin_presets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    plugin_id   INTEGER NOT NULL REFERENCES plugins(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    details     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_presets_plugin ON plugin_presets(plugin_id);

-- PDF manuals attached to a plug-in (Phase 6). Files under uploads/manuals/.
CREATE TABLE IF NOT EXISTS plugin_manuals (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    plugin_id      INTEGER NOT NULL REFERENCES plugins(id) ON DELETE CASCADE,
    filename       TEXT NOT NULL,                 -- stored name under uploads/manuals/
    original_name  TEXT NOT NULL DEFAULT '',
    pages          INTEGER NOT NULL DEFAULT 0,
    chunk_count    INTEGER NOT NULL DEFAULT 0,   -- total chunks once extracted (target while pending)
    index_done     INTEGER NOT NULL DEFAULT 0,   -- chunks embedded so far (progress while pending)
    status         TEXT NOT NULL DEFAULT 'pending', -- pending | ready | error
    error          TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_manuals_plugin ON plugin_manuals(plugin_id, id);

-- Text chunks + embedding vectors (JSON float arrays) for RAG over a plug-in's manuals.
CREATE TABLE IF NOT EXISTS manual_chunks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    manual_id   INTEGER NOT NULL REFERENCES plugin_manuals(id) ON DELETE CASCADE,
    plugin_id   INTEGER NOT NULL REFERENCES plugins(id) ON DELETE CASCADE,
    page        INTEGER NOT NULL DEFAULT 1,
    ord         INTEGER NOT NULL DEFAULT 0,
    text        TEXT NOT NULL DEFAULT '',
    embedding   TEXT NOT NULL DEFAULT '[]'   -- JSON list of floats
);
CREATE INDEX IF NOT EXISTS idx_chunks_plugin ON manual_chunks(plugin_id, manual_id);
CREATE INDEX IF NOT EXISTS idx_chunks_manual ON manual_chunks(manual_id, ord);

-- Studio-wide manuals (Cubase, mastering guides, …) — not tied to one plug-in.
CREATE TABLE IF NOT EXISTS studio_manuals (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    category       TEXT NOT NULL DEFAULT 'general',  -- cubase | mastering | mixing | general
    filename       TEXT NOT NULL,
    original_name  TEXT NOT NULL DEFAULT '',
    source_path    TEXT NOT NULL DEFAULT '',         -- watched folder original (empty if uploaded)
    source_mtime   REAL NOT NULL DEFAULT 0,
    pages          INTEGER NOT NULL DEFAULT 0,
    chunk_count    INTEGER NOT NULL DEFAULT 0,
    index_done     INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'pending',
    error          TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_studio_manuals_cat ON studio_manuals(category, id);

CREATE TABLE IF NOT EXISTS studio_chunks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    manual_id   INTEGER NOT NULL REFERENCES studio_manuals(id) ON DELETE CASCADE,
    page        INTEGER NOT NULL DEFAULT 1,
    ord         INTEGER NOT NULL DEFAULT 0,
    text        TEXT NOT NULL DEFAULT '',
    embedding   TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_studio_chunks_manual ON studio_chunks(manual_id, ord);

-- Cached catalogue embeddings so Producer chat can match questions that do not share tag words.
CREATE TABLE IF NOT EXISTS plugin_search (
    plugin_id  INTEGER PRIMARY KEY REFERENCES plugins(id) ON DELETE CASCADE,
    model      TEXT NOT NULL DEFAULT '',
    digest     TEXT NOT NULL DEFAULT '',
    embedding  TEXT NOT NULL DEFAULT '[]'
);

-- History of Cubase report imports (what changed each time)
CREATE TABLE IF NOT EXISTS import_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    filename    TEXT NOT NULL DEFAULT '',
    found       INTEGER NOT NULL DEFAULT 0,
    added       INTEGER NOT NULL DEFAULT 0,
    changed     INTEGER NOT NULL DEFAULT 0,
    missing     INTEGER NOT NULL DEFAULT 0,
    details     TEXT NOT NULL DEFAULT '{}'
);

-- What changed and when (shown on the Activity page)
CREATE TABLE IF NOT EXISTS activity (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL DEFAULT (datetime('now')),   -- UTC
    kind       TEXT NOT NULL,                              -- project | track | audio | time | plugin | collection | system
    action     TEXT NOT NULL,
    label      TEXT NOT NULL DEFAULT '',
    detail     TEXT NOT NULL DEFAULT '',
    url        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_activity_at ON activity(id DESC);

-- Recently deleted items, kept for a while so Undo works (rows as JSON; files move to instance/trash/)
CREATE TABLE IF NOT EXISTS trash (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,
    label       TEXT NOT NULL DEFAULT '',
    payload     TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
