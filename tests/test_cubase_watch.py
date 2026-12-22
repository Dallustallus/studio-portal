"""Cubase last-saved watch, empty BPM fill, and last-report shortcut."""
import os
import struct
import tempfile
import time
import unittest
from pathlib import Path

from tests.helpers import AppCase, REPORT


def _cpr_with_tempo(bpm: float) -> bytes:
    return (
        b"RIF2xxxxNUND"
        b"MusicalTempo\x00\x00\x00\x00\x05Type\x00\x00\x01\x00\x00\x00\x00\x00\x00\x00\x04"
        b"\x00\x00\x00\x06Flags\x00\x00\x01\x00\x00\x00\x00\x00\x00\x00\x02\x00\x00\x00\x06"
        b"Float\x00\x00\x04" + struct.pack(">d", bpm)
    )


class TempoRead(unittest.TestCase):
    def test_reads_project_tempo(self):
        from app.services import cpr

        self.assertEqual(cpr.tempo_from_bytes(_cpr_with_tempo(126.0)), 126)
        self.assertEqual(cpr.tempo_from_bytes(_cpr_with_tempo(123.999)), 124)
        self.assertIsNone(cpr.tempo_from_bytes(b"RIF2 no tempo here"))


class CubaseWatchApi(AppCase):
    def _write_cpr(self, bpm=120.0):
        fd, path = tempfile.mkstemp(suffix=".cpr")
        os.close(fd)
        Path(path).write_bytes(_cpr_with_tempo(bpm))
        return path

    def test_open_track_fills_empty_bpm_and_date(self):
        path = self._write_cpr(126.0)
        try:
            t = self.mk_track("Detained")
            self.c.put(f"/api/tracks/{t['id']}", json={"cubase_path": path})
            body = self.c.get(f"/api/tracks/{t['id']}").get_json()
            self.assertEqual(body["bpm"], 126)
            self.assertTrue(body["cubase_auto"])
            self.assertRegex(body["cubase_modified"], r"^\d{4}-\d{2}-\d{2}$")
        finally:
            Path(path).unlink(missing_ok=True)

    def test_does_not_overwrite_bpm_or_key(self):
        path = self._write_cpr(126.0)
        try:
            t = self.mk_track("Midnight")
            self.c.put(
                f"/api/tracks/{t['id']}",
                json={"cubase_path": path, "bpm": 129, "musical_key": "G minor"},
            )
            body = self.c.get(f"/api/tracks/{t['id']}").get_json()
            self.assertEqual(body["bpm"], 129)
            self.assertEqual(body["musical_key"], "G minor")
        finally:
            Path(path).unlink(missing_ok=True)

    def test_watch_updates_saved_date(self):
        path = self._write_cpr(100.0)
        try:
            t = self.mk_track("Pulse")
            self.c.put(f"/api/tracks/{t['id']}", json={"cubase_path": path, "cubase_modified": "2020-01-01"})
            later = time.time() + 5
            os.utime(path, (later, later))
            from app.services import cubase_watch

            with self.app.app_context():
                from app.db import get_db

                changed = cubase_watch.sync_track(get_db(), t["id"])
            self.assertTrue(changed["changed"])
            body = self.c.get(f"/api/tracks/{t['id']}").get_json()
            self.assertNotEqual(body["cubase_modified"], "2020-01-01")
            self.assertEqual(body["bpm"], 100)
        finally:
            Path(path).unlink(missing_ok=True)

    def test_mtime_endpoint_returns_bpm(self):
        path = self._write_cpr(90.0)
        try:
            r = self.c.get("/api/cubase-mtime", query_string={"path": path})
            self.assertEqual(r.get_json()["bpm"], 90)
        finally:
            Path(path).unlink(missing_ok=True)

    def test_last_report_shortcut_remembers_path(self):
        if not REPORT.exists():
            self.skipTest("sample report not present")
        lines = REPORT.read_text(encoding="utf-8", errors="replace").splitlines()
        title_i = next(i for i, l in enumerate(lines) if l.strip() == "VST3 Plug-ins")
        header_i = next(i for i in range(title_i, len(lines)) if lines[i].startswith("Name"))
        sample = "\n".join([lines[title_i], "", lines[header_i], lines[header_i + 1], ""])
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(sample)
            path = f.name
        try:
            preview = self.c.post("/api/plugins/import-from-path?mode=preview", json={"path": path})
            self.assertEqual(preview.status_code, 200, preview.data)
            self.assertFalse(self.c.get("/api/plugins/last-report").get_json()["exists"])
            applied = self.c.post("/api/plugins/import-from-path?mode=apply", json={"path": path})
            self.assertEqual(applied.status_code, 200, applied.data)
            last = self.c.get("/api/plugins/last-report").get_json()
            self.assertTrue(last["exists"])
            self.assertEqual(Path(last["path"]), Path(path))
        finally:
            Path(path).unlink(missing_ok=True)
        gone = self.c.get("/api/plugins/last-report").get_json()
        self.assertFalse(gone["exists"])
