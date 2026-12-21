import io
import json
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

from tests.helpers import AppCase


class AutoBackupTests(AppCase):
    S = {"enabled": True, "every": "daily", "hour": 3, "weekday": 0, "keep": 7, "folder": ""}

    def test_schedule_maths(self):
        from app.services.autobackup import is_due, last_slot
        s = dict(self.S)
        now = datetime(2026, 12, 17, 13, 0)
        self.assertEqual(last_slot(now, s), datetime(2026, 12, 17, 3, 0))
        self.assertEqual(last_slot(datetime(2026, 12, 17, 2, 0), s), datetime(2026, 12, 16, 3, 0), "before today's slot -> yesterday's")
        self.assertTrue(is_due(now, s, None))
        self.assertTrue(is_due(now, s, datetime(2026, 12, 17, 2, 59)))
        self.assertFalse(is_due(now, s, datetime(2026, 12, 17, 3, 0)))
        self.assertFalse(is_due(now, {**s, "enabled": False}, None))
        w = {**s, "every": "weekly", "weekday": 0}   # Mondays; 2026-12-17 is a Thursday
        self.assertEqual(last_slot(now, w), datetime(2026, 12, 14, 3, 0))
        self.assertFalse(is_due(now, w, datetime(2026, 12, 15, 9, 0)))
        self.assertTrue(is_due(now, w, datetime(2026, 12, 13, 9, 0)))

    def test_settings_validation(self):
        from app.services.autobackup import clean
        r = clean({"hour": 99, "keep": 0, "every": "hourly", "folder": "  /x  "}, dict(self.S))
        self.assertEqual((r["hour"], r["keep"], r["every"], r["folder"]), (23, 1, "daily", "/x"))

    def test_run_prunes_and_tick_only_when_due(self):
        from app.services import autobackup
        self.c.put("/api/backup/auto", json={"keep": 2})
        for _ in range(3):
            st = autobackup.run_backup(self.app, "test")
            self.assertTrue(st["ok"], st)
            import time; time.sleep(1.1)  # file names carry seconds
        state = self.c.get("/api/backup/auto").get_json()
        self.assertEqual(len(state["files"]), 2)
        name = state["files"][0]["name"]
        z = zipfile.ZipFile(io.BytesIO(self.c.get(f"/api/backup/auto/{name}").data))
        self.assertIn("studio.db", z.namelist())
        self.assertFalse(autobackup.tick(self.app, datetime.now().replace(hour=23, minute=59)), "already backed up today")
        self.assertEqual(self.c.delete(f"/api/backup/auto/{name}").status_code, 200)
        self.assertEqual(self.c.get("/api/backup/auto/..%2Fstudio.db").status_code, 404)

    def test_tick_runs_when_overdue_and_run_endpoint(self):
        from app.services import autobackup
        self.assertTrue(autobackup.tick(self.app), "no backup yet -> catch up")
        self.assertEqual(len(self.c.get("/api/backup/auto").get_json()["files"]), 1)
        self.assertEqual(self.c.post("/api/backup/auto/run").status_code, 200)

    def test_custom_folder(self):
        folder = self.tmp / "elsewhere"
        self.c.put("/api/backup/auto", json={"folder": str(folder)})
        self.c.post("/api/backup/auto/run")
        self.assertEqual(len(list(folder.glob("auto-*.zip"))), 1)


class BackupRoundTrip(AppCase):
    def test_restore_returns_to_snapshot(self):
        self.mk_track("Keep me")
        zbytes = self.c.get("/api/backup").data
        self.mk_track("Added later")
        r = self.c.post("/api/backup/restore", data={"file": (io.BytesIO(zbytes), "b.zip")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.data)
        titles = [t["title"] for s in self.c.get("/api/board").get_json()["stages"] for t in s["tracks"]]
        self.assertEqual(titles, ["Keep me"])

    def test_rejects_garbage_and_traversal(self):
        r = self.c.post("/api/backup/restore", data={"file": (io.BytesIO(b"nope"), "b.zip")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("studio.db", b"x")
            z.writestr("uploads/../../evil.txt", b"x")
        r = self.c.post("/api/backup/restore", data={"file": (io.BytesIO(buf.getvalue()), "b.zip")}, content_type="multipart/form-data")
        self.assertNotEqual(r.status_code, 200)
        self.assertFalse((self.tmp.parent / "evil.txt").exists())


class TrackGenreTests(AppCase):
    def test_genre_round_trip_and_partial_update(self):
        t = self.mk_track("Genre Song")
        self.assertEqual(t.get("genre") or "", "")
        saved = self.c.put(f"/api/tracks/{t['id']}", json={"genre": "  Drum   and bass  "}).get_json()
        self.assertEqual(saved["genre"], "Drum and bass")
        kept = self.c.put(f"/api/tracks/{t['id']}", json={"title": "Genre Song"}).get_json()
        self.assertEqual(kept["genre"], "Drum and bass")
        board = [tr for s in self.c.get("/api/board").get_json()["stages"] for tr in s["tracks"]]
        self.assertEqual(next(tr["genre"] for tr in board if tr["id"] == t["id"]), "Drum and bass")
        exported = json.loads(self.c.get("/api/export/tracks.json").get_data(as_text=True))
        self.assertEqual(exported[0]["genre"], "Drum and bass")
        cleared = self.c.put(f"/api/tracks/{t['id']}", json={"genre": ""}).get_json()
        self.assertEqual(cleared["genre"], "")


class SearchExportTests(AppCase):
    def setUp(self):
        super().setUp()
        self.pr = self.mk_project("Summer EP")
        self.t = self.mk_track("Neon Nights", self.pr["id"])
        self.p = self.mk_plugin("Pro-Q 3", "FabFilter", categories=["EQ"])
        self.c.post(f"/api/plugins/{self.p['id']}/presets", json={"name": "Vocal Air"})
        self.col = self.c.post("/api/collections", json={"name": "Mix bus"}).get_json()

    def test_search_across_everything(self):
        def kinds(q):
            return {(i["kind"], i["title"]) for i in self.c.get(f"/api/search?q={q}").get_json()}
        self.assertIn(("Project", "Summer EP"), kinds("summer"))
        self.assertIn(("Track", "Neon Nights"), kinds("neon"))
        self.c.put(f"/api/tracks/{self.t['id']}", json={"genre": "Synthwave"})
        self.assertIn(("Track", "Neon Nights"), kinds("synthwave"))
        self.assertIn(("Plug-in", "Pro-Q 3"), kinds("fab q"), "tokens are ANDed across name + vendor")
        self.assertIn(("Plug-in", "Pro-Q 3"), kinds("vocal+air"), "preset names are searchable")
        self.assertIn(("Collection", "Mix bus"), kinds("bus"))
        self.assertEqual(self.c.get("/api/search?q=").get_json(), [])
        self.assertEqual(self.c.get("/api/search?q=%25%27%3B--").status_code, 200, "odd characters are harmless")

    def test_exports(self):
        self.c.put(f"/api/plugins/{self.p['id']}", json={"licence_serial": "SECRET-123"})
        j = self.c.get("/api/export/plugins.json")
        self.assertIn("attachment", j.headers["Content-Disposition"])
        self.assertNotIn("SECRET-123", j.get_data(as_text=True), "serials never leave in an export")
        c = self.c.get("/api/export/plugins.csv").get_data(as_text=True)
        self.assertTrue(c.startswith("\ufeff") or c.startswith("Name") or "Name" in c.splitlines()[0])
        self.assertIn("Pro-Q 3", c)
        self.assertIn("Neon Nights", self.c.get("/api/export/tracks.csv").get_data(as_text=True))
        self.assertIn("Genre", self.c.get("/api/export/tracks.csv").get_data(as_text=True).splitlines()[0])
        every = json.loads(self.c.get("/api/export/everything.json").get_data(as_text=True))
        self.assertEqual({"plugins", "tracks", "projects", "collections"} - set(every), set())
        self.assertNotIn("SECRET-123", json.dumps(every))

    def test_csv_formula_cells_are_neutralised(self):
        self.mk_plugin("=HYPERLINK(\"http://x\")", "Evil")
        c = self.c.get("/api/export/plugins.csv").get_data(as_text=True)
        self.assertNotIn(",=HYPERLINK", c)
        self.assertNotIn("\n=HYPERLINK", c)

    def test_print_view(self):
        for q in ("", "?group=function", "?group=none&kind=effect", f"?collection={self.col['id']}"):
            r = self.c.get("/plugins/print" + q)
            self.assertEqual(r.status_code, 200, q)
        self.assertIn("Pro-Q 3", self.c.get("/plugins/print").get_data(as_text=True))

    def test_pages(self):
        for url in ("/activity", "/", "/plugins/", "/settings", "/plugins/reports", "/plugins/collections"):
            self.assertEqual(self.c.get(url).status_code, 200, url)


if __name__ == "__main__":
    unittest.main()
