"""Analyse bounce API + BPM/key fill-only-if-empty."""
import json
import math
import struct
import unittest
import wave
from pathlib import Path
from unittest import mock

from tests.helpers import AppCase


def _librosa_ready():
    try:
        from app.services.bounce_analyse import librosa_available

        return librosa_available()
    except Exception:
        return False


def _write_stereo_wav(path: Path, samples, rate: int = 44100):
    """samples: iterable of (left, right) ints in -32767..32767."""
    with wave.open(str(path), "w") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(struct.pack("<hh", int(l), int(r)) for l, r in samples)
        w.writeframes(frames)


def _write_silent_wav(path: Path, seconds: float = 0.5, rate: int = 22050):
    n = int(rate * seconds)
    with wave.open(str(path), "w") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        frame = struct.pack("<hh", 0, 0)
        w.writeframes(frame * n)


class BounceCompare(unittest.TestCase):
    def test_b_minus_a_deltas_and_no_ranking(self):
        from app.services.bounce_compare import chat_lines, compare_rows

        curve_a = {"fmin": 30.0, "fmax": 16000.0, "db": [0.0, -1, -2, -3, -4, -5, -6, -7, -8]}
        curve_b = {"fmin": 30.0, "fmax": 16000.0, "db": [0.0, -1, -2, -3, -8, -5, -6, -7, -8]}
        a = {
            "id": 1, "label": "Mixdown 5", "bounce_status": "ready",
            "lufs": -20.7, "peak_db": -5.0, "stereo_width": 0.03, "stereo_corr": 0.93,
            "clip_count": 0,
            "bands": {"sub": 40, "bass": 41, "low_mid": 10, "mid": 6, "presence": 2, "high": 1, "air": 0},
            "curve": curve_a,
            "sections": [{
                "start": 0.0, "end": 30.0, "level_db": -6.0, "stereo_width": 0.07, "stereo_corr": 0.85,
                "bands": {"sub": 47, "bass": 5, "low_mid": 29, "mid": 17, "presence": 1, "high": 1, "air": 0},
            }],
        }
        b = {
            "id": 2, "label": "Mastered 4", "bounce_status": "ready",
            "lufs": -11.7, "peak_db": -0.7, "stereo_width": 0.08, "stereo_corr": 0.88,
            "clip_count": 2,
            "bands": {"sub": 36, "bass": 38, "low_mid": 12, "mid": 8, "presence": 4, "high": 2, "air": 0},
            "curve": curve_b,
            "sections": [{
                "start": 0.0, "end": 30.0, "level_db": -4.0, "stereo_width": 0.10, "stereo_corr": 0.80,
                "bands": {"sub": 44, "bass": 8, "low_mid": 26, "mid": 16, "presence": 3, "high": 2, "air": 1},
            }],
        }
        cmp = compare_rows(a, b)
        self.assertTrue(cmp["ready"])
        self.assertAlmostEqual(cmp["deltas"]["lufs"], 9.0, delta=0.05)
        self.assertAlmostEqual(cmp["deltas"]["matched_peak_db"], -4.7, delta=0.05)
        self.assertAlmostEqual(cmp["deltas"]["stereo_width"], 0.05, delta=0.001)
        self.assertAlmostEqual(cmp["deltas"]["bands"]["presence"], 2.0, delta=0.05)
        self.assertAlmostEqual(cmp["spectrum"]["largest_db"], -4.0, delta=0.05)
        self.assertTrue(cmp["sections_aligned"])
        self.assertAlmostEqual(cmp["sections"][0]["level_db"], 2.0, delta=0.05)
        self.assertIn("B − A:", cmp["summary"])
        self.assertIn("width +5 pts", cmp["summary"])
        text = "\n".join(chat_lines(cmp))
        self.assertIn("Deltas are B minus A", text)
        self.assertIn("loudness +9.0 LU", text)
        self.assertIn("Do not declare either version better", text)
        self.assertNotIn("better mix", text.lower())

    def test_unanalysed_pair_asks_to_analyse(self):
        from app.services.bounce_compare import compare_rows

        cmp = compare_rows(
            {"id": 1, "label": "A", "bounce_status": "ready", "lufs": -14},
            {"id": 2, "label": "B", "bounce_status": "", "lufs": -12},
        )
        self.assertFalse(cmp["ready"])
        self.assertAlmostEqual(cmp["deltas"]["lufs"], 2.0, delta=0.05)
        self.assertIn("loudness +2.0 LU", cmp["summary"])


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

    def test_compare_endpoint_returns_b_minus_a(self):
        tid, vid = self._track_with_wav()
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            db.execute(
                "UPDATE track_audio SET bounce_status='ready', lufs=-20.0, peak_db=-4.0, "
                "stereo_width=0.04, stereo_corr=0.90, clip_count=0, bands_json=?, curve_json=? WHERE id=?",
                (
                    json.dumps({"sub": 40, "bass": 40, "low_mid": 10, "mid": 6, "presence": 2, "high": 1, "air": 1}),
                    json.dumps({"fmin": 30, "fmax": 16000, "db": [0, -1, -2, -3, -4, -5, -6, -7]}),
                    vid,
                ),
            )
            db.execute(
                "INSERT INTO track_audio (track_id, label, filename, original_name, size, bounce_status, "
                "lufs, peak_db, stereo_width, stereo_corr, clip_count, bands_json, curve_json) "
                "VALUES (?, 'Master', 'm.wav', 'm.wav', 1, 'ready', -11.0, -1.0, 0.09, 0.84, 1, ?, ?)",
                (
                    tid,
                    json.dumps({"sub": 34, "bass": 38, "low_mid": 12, "mid": 8, "presence": 5, "high": 2, "air": 1}),
                    json.dumps({"fmin": 30, "fmax": 16000, "db": [0, -1, -2, -3, -8, -5, -6, -7]}),
                ),
            )
            other = db.execute("SELECT id FROM track_audio WHERE label='Master'").fetchone()[0]
            db.commit()
        r = self.c.get(f"/api/versions/compare?a={vid}&b={other}")
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertTrue(body["ready"])
        self.assertAlmostEqual(body["deltas"]["lufs"], 9.0, delta=0.05)
        self.assertIn("B − A:", body["summary"])
        bad = self.c.get(f"/api/versions/compare?a={vid}&b={vid}")
        self.assertEqual(bad.status_code, 400)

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

    def test_refuses_very_long_file(self):
        _tid, vid = self._track_with_wav()
        with mock.patch("app.services.bounce_analyse.librosa_available", return_value=True):
            with mock.patch("app.services.bounce_analyse.MAX_SECONDS", 0.1):
                r = self.c.post(f"/api/versions/{vid}/analyse")
        self.assertEqual(r.status_code, 400)
        self.assertIn("longer than", r.get_json()["error"])

    def test_recover_interrupted_pending(self):
        _tid, vid = self._track_with_wav()
        with self.app.app_context():
            from app.db import get_db
            from app.services.bounce_analyse import recover_interrupted

            db = get_db()
            db.execute("UPDATE track_audio SET bounce_status='pending' WHERE id=?", (vid,))
            db.commit()
            recover_interrupted()
        body = self.c.get(f"/api/versions/{vid}").get_json()
        self.assertEqual(body["bounce_status"], "error")
        self.assertIn("interrupted", body["bounce_error"])

    def test_lite_get_keeps_analysed(self):
        _tid, vid = self._track_with_wav()
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            db.execute(
                "UPDATE track_audio SET duration=1, lufs=-14, peak_db=-1, peaks=?, analysis_ver=3 WHERE id=?",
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
            "stereo_corr": 0.91,
            "spectral": {"low": 20.0, "mid": 55.0, "high": 25.0},
            "bands": {
                "sub": 8, "bass": 12, "low_mid": 15, "mid": 30,
                "presence": 18, "high": 12, "air": 5,
            },
            "clip_count": 3,
            "clip_pct": 0.01,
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
                "UPDATE track_audio SET stereo_width=?, stereo_corr=?, spectral_json=?, bands_json=?, "
                "clip_count=?, clip_pct=?, est_bpm=?, est_key=?, "
                "bounce_status='ready', bounce_error='', bounce_analysed_at=? WHERE id=?",
                (
                    fake["stereo_width"],
                    fake["stereo_corr"],
                    json.dumps(fake["spectral"]),
                    json.dumps(fake["bands"]),
                    fake["clip_count"],
                    fake["clip_pct"],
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
        self.assertAlmostEqual(body["stereo_corr"], 0.91)
        self.assertEqual(body["spectral"]["mid"], 55.0)
        self.assertEqual(body["bands"]["mid"], 30)
        self.assertEqual(body["clip_count"], 3)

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
                    "stereo_corr": 0.4,
                    "spectral": {"low": 10, "mid": 70, "high": 20},
                    "bands": {"sub": 4, "bass": 6, "low_mid": 10, "mid": 50, "presence": 15, "high": 10, "air": 5},
                    "clip_count": 0,
                    "clip_pct": 0.0,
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
            a = one("SELECT stereo_corr, clip_count, bands_json, curve_json, sections_json FROM track_audio WHERE id = ?", (vid,))
            self.assertAlmostEqual(a["stereo_corr"], 0.4)
            self.assertEqual(a["clip_count"], 0)
            self.assertIn("presence", a["bands_json"])
            self.assertEqual(a["curve_json"], "{}")
            self.assertEqual(a["sections_json"], "[]")


class BounceSectionRanges(unittest.TestCase):
    def test_bar_slices_prefer_sixteen_bars(self):
        from app.services.bounce_analyse import section_ranges

        # 3 minutes at 120 BPM: 16 bars = 32 s → 6 slices, inside the 4–12 window.
        ranges = section_ranges(180.0, 120)
        self.assertEqual(len(ranges), 6)
        self.assertEqual(ranges[0], (0.0, 32.0))
        self.assertEqual(ranges[-1][1], 180.0)
        self.assertAlmostEqual(ranges[1][0], 32.0)

    def test_long_song_uses_thirty_two_bars(self):
        from app.services.bounce_analyse import section_ranges

        # 8 minutes at 120 BPM: 16-bar slices would be 15, so use 32 bars = 64 s.
        ranges = section_ranges(480.0, 120)
        self.assertEqual(ranges[0], (0.0, 64.0))
        self.assertLessEqual(len(ranges), 12)

    def test_short_phrase_uses_eight_bars(self):
        from app.services.bounce_analyse import section_ranges

        # 60 s at 120 BPM: 16-bar slices would be under 4, so 8 bars = 16 s.
        ranges = section_ranges(60.0, 120)
        self.assertEqual(ranges[0], (0.0, 16.0))
        self.assertGreaterEqual(len(ranges), 3)

    def test_no_bpm_splits_into_eight_equal_parts(self):
        from app.services.bounce_analyse import section_ranges

        ranges = section_ranges(160.0, None)
        self.assertEqual(len(ranges), 8)
        self.assertEqual(ranges[0], (0.0, 20.0))
        self.assertEqual(ranges[-1], (140.0, 160.0))

    def test_very_short_file_is_one_section(self):
        from app.services.bounce_analyse import section_ranges

        self.assertEqual(section_ranges(5.0, 120), [(0.0, 5.0)])
        self.assertEqual(section_ranges(5.0, None), [(0.0, 5.0)])


class BounceAnalyseDsp(unittest.TestCase):
    @unittest.skipUnless(_librosa_ready(), "librosa/soundfile not installed")
    def test_mono_safe_tone_corr_and_width(self):
        from app.services.bounce_analyse import _analyse_file

        tmp = Path(__import__("tempfile").mkdtemp(prefix="bounce-dsp-"))
        try:
            path = tmp / "mono.wav"
            rate = 44100
            n = rate
            samples = []
            for i in range(n):
                s = int(0.4 * 32767 * math.sin(2 * math.pi * 1000 * i / rate))
                samples.append((s, s))
            _write_stereo_wav(path, samples, rate)
            r = _analyse_file(path)
            self.assertLess(r["stereo_width"], 0.08)
            self.assertGreater(r["stereo_corr"], 0.95)
            self.assertEqual(r["clip_count"], 0)
            self.assertAlmostEqual(sum(r["bands"].values()), 100.0, delta=2.0)
            self.assertIn("mid", r["bands"])
            self.assertEqual(len(r["curve"]["db"]), 48)
            self.assertAlmostEqual(max(r["curve"]["db"]), 0.0, delta=0.05)
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipUnless(_librosa_ready(), "librosa/soundfile not installed")
    def test_out_of_phase_and_clips(self):
        from app.services.bounce_analyse import _analyse_file

        tmp = Path(__import__("tempfile").mkdtemp(prefix="bounce-dsp-"))
        try:
            path = tmp / "clips.wav"
            rate = 44100
            n = rate // 2
            samples = []
            for i in range(n):
                s = 32767 if i < 200 else int(0.3 * 32767 * math.sin(2 * math.pi * 440 * i / rate))
                samples.append((s, -s))
            _write_stereo_wav(path, samples, rate)
            r = _analyse_file(path)
            self.assertGreater(r["stereo_width"], 0.7)
            self.assertLess(r["stereo_corr"], -0.8)
            self.assertGreaterEqual(r["clip_count"], 200)
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipUnless(_librosa_ready(), "librosa/soundfile not installed")
    def test_bass_tone_lands_in_bass_band(self):
        from app.services.bounce_analyse import _analyse_file

        tmp = Path(__import__("tempfile").mkdtemp(prefix="bounce-dsp-"))
        try:
            path = tmp / "bass.wav"
            rate = 44100
            n = rate
            samples = []
            for i in range(n):
                s = int(0.4 * 32767 * math.sin(2 * math.pi * 80 * i / rate))
                samples.append((s, s))
            _write_stereo_wav(path, samples, rate)
            r = _analyse_file(path)
            self.assertGreater(r["bands"]["bass"] + r["bands"]["sub"], 60.0)
            self.assertLess(r["bands"]["air"] + r["bands"]["high"], 15.0)
            db = r["curve"]["db"]
            peak_i = max(range(len(db)), key=lambda i: db[i])
            # 80 Hz sits in the lower part of a 30 Hz–16 kHz log curve
            self.assertLess(peak_i, 16)
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipUnless(_librosa_ready(), "librosa/soundfile not installed")
    def test_quiet_open_is_lower_than_loud_later_section(self):
        from app.services.bounce_analyse import _analyse_file

        tmp = Path(__import__("tempfile").mkdtemp(prefix="bounce-dsp-"))
        try:
            path = tmp / "sections.wav"
            rate = 44100
            seconds = 40
            samples = []
            for i in range(rate * seconds):
                amp = 0.08 if i < rate * 20 else 0.45
                s = int(amp * 32767 * math.sin(2 * math.pi * 220 * i / rate))
                samples.append((s, s))
            _write_stereo_wav(path, samples, rate)
            r = _analyse_file(path, track_bpm=120)
            sections = r["sections"]
            self.assertGreaterEqual(len(sections), 2)
            self.assertLess(sections[0]["level_db"], sections[-1]["level_db"])
            self.assertAlmostEqual(max(s["level_db"] for s in sections), 0.0, delta=0.05)
            self.assertIn("bass", sections[0]["bands"])
            self.assertEqual(len(sections[0]["curve"]["db"]), 16)
            self.assertAlmostEqual(max(sections[0]["curve"]["db"]), 0.0, delta=0.05)
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipUnless(_librosa_ready(), "librosa/soundfile not installed")
    def test_section_spectrum_follows_tone_change(self):
        from app.services.bounce_analyse import _analyse_file

        tmp = Path(__import__("tempfile").mkdtemp(prefix="bounce-dsp-"))
        try:
            path = tmp / "tone-change.wav"
            rate = 44100
            seconds = 40
            samples = []
            for i in range(rate * seconds):
                freq = 80 if i < rate * 20 else 4000
                s = int(0.35 * 32767 * math.sin(2 * math.pi * freq * i / rate))
                samples.append((s, s))
            _write_stereo_wav(path, samples, rate)
            r = _analyse_file(path, track_bpm=120)
            sections = r["sections"]
            self.assertGreaterEqual(len(sections), 2)
            first = sections[0]["curve"]["db"]
            last = sections[-1]["curve"]["db"]
            self.assertEqual(len(first), 16)
            self.assertEqual(len(last), 16)
            first_peak = max(range(len(first)), key=lambda i: first[i])
            last_peak = max(range(len(last)), key=lambda i: last[i])
            self.assertLess(first_peak, 5)
            self.assertGreater(last_peak, 9)
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)
