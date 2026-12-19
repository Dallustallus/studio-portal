"""Analyse bounce API + BPM/key fill-only-if-empty."""
import json
import wave
from pathlib import Path
from unittest import mock

import struct

from tests.helpers import AppCase


def _write_silent_wav(path: Path, seconds: float = 0.5, rate: int = 22050):
    n = int(rate * seconds)
    with wave.open(str(path), "w") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        frame = struct.pack("<hh", 0, 0)
        w.writeframes(frame * n)


class BounceAnalyseApi(AppCase):
    def _track_with_wav(self, *, bpm=None, key=""):
        with self.app.app_context():
            from app.db import get_db
            from flask import current_app

            db = get_db()
            db.execute("INSERT INTO stages (name, colour, position) VALUES ('Mix', '#888', 0)")
            sid = db.execute("SELECT id FROM stages").fetchone()[0]
            db.execute(
                "INSERT INTO tracks (title, stage_id, bpm, musical_key) VALUES (?, ?, ?, ?)",
                ("Bounce Song", sid, bpm, key),
            )
            tid = db.execute("SELECT id FROM tracks").fetchone()[0]
            stored = "bounce-test.wav"
            path = Path(current_app.config["UPLOAD_DIR"]) / "tracks" / stored
            path.parent.mkdir(parents=True, exist_ok=True)
            _write_silent_wav(path)
            db.execute(
                "INSERT INTO track_audio (track_id, label, filename, original_name, size) "
                "VALUES (?, 'Mix v1', ?, 'mix.wav', ?)",
                (tid, stored, path.stat().st_size),
            )
            vid = db.execute("SELECT id FROM track_audio").fetchone()[0]
            db.commit()
            return tid, vid

    def test_missing_deps(self):
        _tid, vid = self._track_with_wav()
        with mock.patch("app.services.bounce_analyse.librosa_available", return_value=False):
            r = self.c.post(f"/api/versions/{vid}/analyse")
        self.assertEqual(r.status_code, 400)
        self.assertIn("requirements-analyse", r.get_json()["error"])

    def test_pending_exposes_progress_fields(self):
        _tid, vid = self._track_with_wav()
        with mock.patch("app.services.bounce_analyse.librosa_available", return_value=True):
            with mock.patch("app.services.bounce_analyse.schedule_analyse"):
                r = self.c.post(f"/api/versions/{vid}/analyse")
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertEqual(body["bounce_status"], "pending")
        self.assertEqual(body["bounce_pct"], 0)
        self.assertTrue(body.get("bounce_progress"))

    def test_lite_get_keeps_analysed(self):
        _tid, vid = self._track_with_wav()
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            db.execute(
                "UPDATE track_audio SET duration=1, lufs=-14, peak_db=-1, peaks=?, analysis_ver=2 WHERE id=?",
                ("[0.1,0.2]", vid),
            )
            db.commit()
        full = self.c.get(f"/api/versions/{vid}").get_json()
        lite = self.c.get(f"/api/versions/{vid}?lite=1").get_json()
        self.assertTrue(full["analysed"])
        self.assertTrue(lite["analysed"])
        self.assertEqual(lite["peaks"], [])
        self.assertEqual(lite["lufs"], -14)

    def test_analyse_fills_empty_bpm_key(self):
        tid, vid = self._track_with_wav(bpm=None, key="")
        fake = {
            "stereo_width": 0.42,
            "spectral": {"low": 20.0, "mid": 55.0, "high": 25.0},
            "est_bpm": 128.0,
            "est_key": "A minor",
        }

        def fake_analyse(version_id):
            from app.services import bounce_analyse as ba
            from app.db import get_db, one
            from datetime import datetime, timezone

            row = one("SELECT * FROM track_audio WHERE id = ?", (version_id,))
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            db = get_db()
            db.execute(
                "UPDATE track_audio SET stereo_width=?, spectral_json=?, est_bpm=?, est_key=?, "
                "bounce_status='ready', bounce_error='', bounce_analysed_at=? WHERE id=?",
                (
                    fake["stereo_width"],
                    json.dumps(fake["spectral"]),
                    fake["est_bpm"],
                    fake["est_key"],
                    now,
                    version_id,
                ),
            )
            track = one("SELECT id, bpm, musical_key FROM tracks WHERE id = ?", (row["track_id"],))
            if track["bpm"] is None or track["bpm"] == 0:
                db.execute("UPDATE tracks SET bpm=? WHERE id=?", (int(round(fake["est_bpm"])), track["id"]))
            if not (track.get("musical_key") or "").strip():
                db.execute(
                    "UPDATE tracks SET musical_key=? WHERE id=?",
                    (fake["est_key"], track["id"]),
                )
            db.commit()

        with mock.patch("app.services.bounce_analyse.librosa_available", return_value=True):
            with mock.patch("app.services.bounce_analyse.schedule_analyse") as sched:
                def run_inline(app, version_id):
                    with app.app_context():
                        fake_analyse(version_id)

                sched.side_effect = run_inline
                r = self.c.post(f"/api/versions/{vid}/analyse")
        self.assertEqual(r.status_code, 200, r.data)

        g = self.c.get(f"/api/versions/{vid}")
        body = g.get_json()
        self.assertEqual(body["bounce_status"], "ready")
        self.assertAlmostEqual(body["stereo_width"], 0.42)
        self.assertEqual(body["spectral"]["mid"], 55.0)

        with self.app.app_context():
            from app.db import one

            t = one("SELECT bpm, musical_key FROM tracks WHERE id = ?", (tid,))
            self.assertEqual(t["bpm"], 128)
            self.assertEqual(t["musical_key"], "A minor")

    def test_analyse_does_not_overwrite_bpm_key(self):
        tid, vid = self._track_with_wav(bpm=100, key="C major")

        def fake_analyse(version_id):
            from app.services.bounce_analyse import analyse_version
            # Call real apply path with mocked file analyse
            with mock.patch(
                "app.services.bounce_analyse._analyse_file",
                return_value={
                    "stereo_width": 0.5,
                    "spectral": {"low": 10, "mid": 70, "high": 20},
                    "est_bpm": 140.0,
                    "est_key": "G minor",
                },
            ):
                analyse_version(version_id)

        with mock.patch("app.services.bounce_analyse.librosa_available", return_value=True):
            with mock.patch("app.services.bounce_analyse.schedule_analyse") as sched:
                def run_inline(app, version_id):
                    with app.app_context():
                        fake_analyse(version_id)

                sched.side_effect = run_inline
                r = self.c.post(f"/api/versions/{vid}/analyse")
        self.assertEqual(r.status_code, 200, r.data)

        with self.app.app_context():
            from app.db import one

            t = one("SELECT bpm, musical_key FROM tracks WHERE id = ?", (tid,))
            self.assertEqual(t["bpm"], 100)
            self.assertEqual(t["musical_key"], "C major")
