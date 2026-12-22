"""SQLite helpers (one connection per request)."""
import json
import sqlite3
from pathlib import Path

from flask import current_app, g

DEFAULT_STAGES = [
    ("Idea", "#e6c34a"),
    ("Recording", "#5b8def"),
    ("Mix", "#e0a43a"),
    ("Master", "#e0623a"),
    ("Complete", "#4cc38a"),
]

DEFAULT_TEMPLATES = [
    ("Recording", [
        "Tempo and key set in the project",
        "Click / guide track printed",
        "Mic and gear setup noted",
        "Takes recorded",
        "Comp the best takes",
        "Edit and clean up noise",
    ]),
    ("Mix", [
        "Gain staging and rough balance",
        "Vocal tuning and editing",
        "EQ pass",
        "Compression and dynamics",
        "Reverb and delay sends",
        "Automation",
        "Stereo width and mono check",
        "Compare against a reference track",
        "Leave headroom (peaks around -6 dB)",
        "Export the mixdown",
    ]),
    ("Master", [
        "Loudness target set (e.g. -14 LUFS for streaming)",
        "True-peak ceiling at -1 dBTP",
        "Check on headphones, monitors and phone",
        "Mono compatibility check",
        "Sequence and gaps (albums / EPs)",
        "Export 24-bit WAV master",
        "Export 16-bit / 44.1 kHz dithered WAV",
        "Export MP3 preview",
    ]),
    ("Artwork", [
        "Cover art at 3000 x 3000 px",
        "Title and artist text checked",
        "Thumbnail readability test",
        "Export RGB JPG / PNG",
        "Credits / liner notes",
    ]),
    ("Metadata & release", [
        "ISRC assigned",
        "Title and artist spelling checked",
        "Songwriters and splits agreed",
        "Genre and mood tags",
        "Lyrics ready",
        "Uploaded to distributor",
        "Release date scheduled",
        "Pre-save link created",
        "Teaser posts planned",
    ]),
]


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=30)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# Additive column migrations for databases created before a field existed.
_MIGRATIONS = [
    ("plugins", "enabled", "INTEGER NOT NULL DEFAULT 1"),
    ("tracks", "audio_file", "TEXT NOT NULL DEFAULT ''"),
    ("tracks", "audio_name", "TEXT NOT NULL DEFAULT ''"),
    ("tracks", "isrc", "TEXT NOT NULL DEFAULT ''"),
    ("tracks", "credits", "TEXT NOT NULL DEFAULT '[]'"),
    ("tracks", "cubase_path", "TEXT NOT NULL DEFAULT ''"),
    ("tracks", "cubase_modified", "TEXT NOT NULL DEFAULT ''"),
    ("tracks", "genre", "TEXT NOT NULL DEFAULT ''"),
    ("plugins", "fail_note", "TEXT NOT NULL DEFAULT ''"),
    ("plugins", "failed_at", "TEXT NOT NULL DEFAULT ''"),
    ("plugins", "keep_status", "TEXT NOT NULL DEFAULT ''"),
    ("plugins", "missing", "INTEGER NOT NULL DEFAULT 0"),
    ("plugins", "licence_type", "TEXT NOT NULL DEFAULT ''"),
    ("plugins", "licence_serial", "TEXT NOT NULL DEFAULT ''"),
    ("plugins", "licence_source", "TEXT NOT NULL DEFAULT ''"),
    ("plugins", "licence_price", "REAL"),
    ("plugins", "licence_currency", "TEXT NOT NULL DEFAULT '£'"),
    ("plugins", "licence_date", "TEXT NOT NULL DEFAULT ''"),
    ("plugins", "licence_renewal", "TEXT NOT NULL DEFAULT ''"),
    ("plugins", "licence_notes", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "analysis_ver", "INTEGER NOT NULL DEFAULT 0"),
    ("projects", "archived", "INTEGER NOT NULL DEFAULT 0"),
    ("projects", "cover_file", "TEXT NOT NULL DEFAULT ''"),
    ("projects", "upc", "TEXT NOT NULL DEFAULT ''"),
    ("projects", "release_date", "TEXT NOT NULL DEFAULT ''"),
    ("studio_manuals", "source_path", "TEXT NOT NULL DEFAULT ''"),
    ("studio_manuals", "source_mtime", "REAL NOT NULL DEFAULT 0"),
    ("plugin_manuals", "index_done", "INTEGER NOT NULL DEFAULT 0"),
    ("studio_manuals", "index_done", "INTEGER NOT NULL DEFAULT 0"),
    ("track_audio", "stereo_width", "REAL"),
    ("track_audio", "spectral_json", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "est_bpm", "REAL"),
    ("track_audio", "est_key", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "bounce_status", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "bounce_error", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "bounce_analysed_at", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "bounce_progress", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "bounce_pct", "INTEGER NOT NULL DEFAULT 0"),
    ("track_audio", "bands_json", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "stereo_corr", "REAL"),
    ("track_audio", "clip_count", "INTEGER"),
    ("track_audio", "clip_pct", "REAL"),
    ("track_audio", "curve_json", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "sections_json", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "source_path", "TEXT NOT NULL DEFAULT ''"),
    ("track_audio", "source_mtime", "REAL NOT NULL DEFAULT 0"),
    ("track_audio", "source_size", "INTEGER NOT NULL DEFAULT 0"),
    ("track_audio", "short_term_max", "REAL"),
    ("track_audio", "lra", "REAL"),
]


def _schema_path() -> Path:
    here = Path(__file__).resolve().parent / "schema.sql"
    if here.is_file():
        return here
    # PyInstaller: schema shipped as data next to the extracted app package
    import sys
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        bundled = Path(sys._MEIPASS) / "app" / "schema.sql"
        if bundled.is_file():
            return bundled
    return here


def init_db(app) -> None:
    """Create tables, apply additive migrations and seed defaults. Safe to run repeatedly."""
    schema = _schema_path().read_text(encoding="utf-8")
    db = sqlite3.connect(app.config["DATABASE"], timeout=30)
    try:
        # columns first, so schema statements that reference them (indexes) never fail
        existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, col, decl in _MIGRATIONS:
            if table in existing:
                cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
                if col not in cols:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        db.executescript(schema)

        if db.execute("SELECT COUNT(*) FROM stages").fetchone()[0] == 0:
            db.executemany(
                "INSERT INTO stages (name, colour, position) VALUES (?, ?, ?)",
                [(n, c, i) for i, (n, c) in enumerate(DEFAULT_STAGES)],
            )
        if db.execute("SELECT COUNT(*) FROM checklist_templates").fetchone()[0] == 0:
            db.executemany(
                "INSERT INTO checklist_templates (name, items, position) VALUES (?, ?, ?)",
                [(n, json.dumps(items), i) for i, (n, items) in enumerate(DEFAULT_TEMPLATES)],
            )

        # Move the old single "preview" file of a track into the versions table.
        legacy = db.execute(
            "SELECT id, audio_file, audio_name FROM tracks WHERE audio_file != ''"
        ).fetchall()
        for tid, fname, oname in legacy:
            size = 0
            p = Path(app.config["UPLOAD_DIR"], "tracks", fname)
            if p.is_file():
                size = p.stat().st_size
            db.execute(
                "INSERT INTO track_audio (track_id, label, filename, original_name, size) "
                "VALUES (?, ?, ?, ?, ?)",
                (tid, "Preview", fname, oname, size),
            )
            db.execute("UPDATE tracks SET audio_file = '', audio_name = '' WHERE id = ?", (tid,))

        # Encrypt plaintext assistant API keys / licence serials (Windows DPAPI). Idempotent.
        from .services import secrets

        secrets.migrate_db(db)
        db.commit()
    finally:
        db.close()


def get_setting(key, default=None):
    r = get_db().execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def set_setting(key, value) -> None:
    db = get_db()
    db.execute(
        "INSERT INTO app_settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value)),
    )
    db.commit()


def rows(sql, args=()):
    return [dict(r) for r in get_db().execute(sql, args).fetchall()]


def one(sql, args=()):
    r = get_db().execute(sql, args).fetchone()
    return dict(r) if r else None
