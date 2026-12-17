import unittest
from pathlib import Path

from tests.helpers import AppCase


class UndoTests(AppCase):
    def files(self, sub):
        return sorted(p.name for p in Path(self.app.config["UPLOAD_DIR"], sub).glob("*"))

    def test_track_delete_and_undo_brings_back_everything(self):
        pr = self.mk_project("Album")
        t = self.mk_track("Midnight", pr["id"])
        v = self.upload_audio(t["id"])
        self.c.post(f"/api/tracks/{t['id']}/comments", json={"audio_id": v["id"], "at_seconds": 3, "text": "snare"})
        self.c.post(f"/api/tracks/{t['id']}/time", json={"minutes": 30})
        pl = self.mk_plugin()
        self.c.post("/api/usage", json={"plugin_id": pl["id"], "track_id": t["id"]})
        self.assertEqual(len(self.files("tracks")), 1)

        r = self.c.delete(f"/api/tracks/{t['id']}").get_json()
        self.assertTrue(r["undo"]["id"])
        self.assertEqual(self.c.get(f"/api/tracks/{t['id']}").status_code, 404)
        self.assertEqual(self.files("tracks"), [], "audio file moves to the recycle bin")

        res = self.c.post(f"/api/undo/{r['undo']['id']}")
        self.assertEqual(res.status_code, 200, res.data)
        d = self.c.get(f"/api/tracks/{t['id']}").get_json()
        self.assertEqual((d["title"], d["project_id"], len(d["versions"]), len(d["comments"])), ("Midnight", pr["id"], 1, 1))
        self.assertEqual(d["time_seconds"], 1800)
        self.assertEqual(len(self.files("tracks")), 1)
        self.assertEqual(self.c.get(f"/api/tracks/{t['id']}/plugins").get_json()[0]["plugin"], "Test EQ")
        self.assertEqual(self.c.post(f"/api/undo/{r['undo']['id']}").status_code, 409, "can only undo once")

    def test_track_undo_when_project_is_gone_falls_back_to_no_project(self):
        pr = self.mk_project()
        t = self.mk_track("X", pr["id"])
        u = self.c.delete(f"/api/tracks/{t['id']}").get_json()["undo"]
        self.c.delete(f"/api/projects/{pr['id']}")
        self.assertEqual(self.c.post(f"/api/undo/{u['id']}").status_code, 200)
        self.assertIsNone(self.c.get(f"/api/tracks/{t['id']}").get_json()["project_id"])

    def test_project_undo_relinks_its_tracks(self):
        pr = self.mk_project()
        t = self.mk_track("A", pr["id"])
        u = self.c.delete(f"/api/projects/{pr['id']}").get_json()["undo"]
        self.assertIsNone(self.c.get(f"/api/tracks/{t['id']}").get_json()["project_id"])
        self.c.post(f"/api/undo/{u['id']}")
        self.assertEqual(self.c.get(f"/api/tracks/{t['id']}").get_json()["project_id"], pr["id"])

    def test_plugin_undo_restores_images_presets_collections(self):
        p = self.mk_plugin("Comp", "Vendor")
        self.upload_image(p["id"])
        self.c.post(f"/api/plugins/{p['id']}/presets", json={"name": "Warm"})
        col = self.c.post("/api/collections", json={"name": "Vocal"}).get_json()
        self.c.post(f"/api/collections/{col['id']}/plugins", json={"plugin_id": p["id"]})
        u = self.c.delete(f"/api/plugins/{p['id']}").get_json()["undo"]
        self.assertEqual(self.files("plugins"), [])
        self.assertEqual(self.c.post(f"/api/undo/{u['id']}").status_code, 200)
        back = [x for x in self.c.get("/api/plugins").get_json() if x["id"] == p["id"]][0]
        self.assertEqual((len(back["images"]), back["presets"], back["collections"]), (1, ["Warm"], [col["id"]]))
        self.assertEqual(len(self.files("plugins")), 1)

    def test_plugin_undo_conflict_is_reported_not_crashed(self):
        p = self.mk_plugin("Same", "V")
        u = self.c.delete(f"/api/plugins/{p['id']}").get_json()["undo"]
        self.mk_plugin("Same", "V")
        r = self.c.post(f"/api/undo/{u['id']}")
        self.assertEqual(r.status_code, 409)
        self.assertIn("already exists", r.get_json()["error"])

    def test_collection_version_preset_template_time(self):
        col = self.c.post("/api/collections", json={"name": "C"}).get_json()
        u = self.c.delete(f"/api/collections/{col['id']}").get_json()["undo"]
        self.c.post(f"/api/undo/{u['id']}")
        self.assertEqual(self.c.get(f"/api/collections/{col['id']}").status_code, 200)

        t = self.mk_track()
        v = self.upload_audio(t["id"])
        u = self.c.delete(f"/api/versions/{v['id']}").get_json()["undo"]
        self.assertEqual(self.files("tracks"), [])
        self.c.post(f"/api/undo/{u['id']}")
        self.assertEqual(len(self.c.get(f"/api/tracks/{t['id']}").get_json()["versions"]), 1)

        p = self.mk_plugin()
        pr = self.c.post(f"/api/plugins/{p['id']}/presets", json={"name": "P"}).get_json()
        u = self.c.delete(f"/api/presets/{pr['id']}").get_json()["undo"]
        self.c.post(f"/api/undo/{u['id']}")
        self.assertEqual(len(self.c.get(f"/api/plugins/{p['id']}/presets").get_json()), 1)

        tpl = self.c.get("/api/templates").get_json()[0]
        u = self.c.delete(f"/api/templates/{tpl['id']}").get_json()["undo"]
        self.c.post(f"/api/undo/{u['id']}")
        self.assertIn(tpl["id"], [x["id"] for x in self.c.get("/api/templates").get_json()])

        e = self.c.post(f"/api/tracks/{t['id']}/time", json={"minutes": 10}).get_json()["time_entries"][0]
        u = self.c.delete(f"/api/time/{e['id']}").get_json()["undo"]
        self.assertEqual(self.c.get(f"/api/tracks/{t['id']}").get_json()["time_seconds"], 0)
        self.c.post(f"/api/undo/{u['id']}")
        self.assertEqual(self.c.get(f"/api/tracks/{t['id']}").get_json()["time_seconds"], 600)

    def test_recycle_bin_lists_and_purges(self):
        t = self.mk_track()
        self.c.delete(f"/api/tracks/{t['id']}")
        self.assertEqual(self.c.get("/api/trash").get_json()[0]["label"], "Song")
        from app.db import get_db
        from app.services import trash
        with self.app.app_context():
            db = get_db()
            db.execute("UPDATE trash SET created_at = datetime('now', '-30 days')")
            db.commit()
            self.assertEqual(trash.purge(db), 1)
        self.assertEqual(self.c.get("/api/trash").get_json(), [])


class ActivityTests(AppCase):
    def test_changes_are_logged_newest_first(self):
        pr = self.mk_project("Album")
        t = self.mk_track("Song", pr["id"])
        stages = self.c.get("/api/board").get_json()["stages"]
        self.c.put(f"/api/tracks/{t['id']}", json={"title": "Song", "stage_id": stages[2]["id"]})
        self.c.post(f"/api/tracks/{t['id']}/time", json={"minutes": 20})
        p = self.mk_plugin("Verb")
        self.c.put(f"/api/plugins/{p['id']}", json={"enabled": False, "fail_note": "crashes"})
        self.c.delete(f"/api/tracks/{t['id']}")
        acts = self.c.get("/api/activity").get_json()
        actions = [a["action"] for a in acts]
        self.assertEqual(actions[0], "Deleted track")
        for want in ("Created project", "Created track", "Moved track", "Logged time", "Added plug-in", "Marked plug-in as failed"):
            self.assertIn(want, actions)
        moved = next(a for a in acts if a["action"] == "Moved track")
        self.assertIn("→", moved["detail"])
        only = self.c.get("/api/activity?kind=plugin").get_json()
        self.assertTrue(only and all(a["kind"] == "plugin" for a in only))

    def test_pagination(self):
        for i in range(5):
            self.mk_project(f"P{i}")
        first = self.c.get("/api/activity?limit=2").get_json()
        self.assertEqual(len(first), 3, "asks for limit+1 so the page knows there is more")
        nxt = self.c.get(f"/api/activity?limit=2&before={first[1]['id']}").get_json()
        self.assertTrue(all(a["id"] < first[1]["id"] for a in nxt))


if __name__ == "__main__":
    unittest.main()
