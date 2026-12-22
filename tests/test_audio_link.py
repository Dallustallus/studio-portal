"""Linked audio versions: play the original file, freeze a portal copy, unfreeze back."""
import unittest
from pathlib import Path

from tests.helpers import AppCase


class AudioLinkTests(AppCase):
    def _wav(self, name="mix.wav", data=b"RIFFLINKWAVE"):
        path = self.tmp / "bounces" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def _copies(self):
        folder = Path(self.app.config["UPLOAD_DIR"], "tracks")
        return sorted(p.name for p in folder.glob("*") if p.is_file())

    def test_upload_stays_a_portal_copy(self):
        t = self.mk_track()
        v = self.upload_audio(t["id"])
        self.assertTrue(v["frozen"])
        self.assertFalse(v["linked"])
        self.assertFalse(v["can_unfreeze"])
        self.assertEqual(v["url"], f"/media/versions/{v['id']}")
        self.assertEqual(len(self._copies()), 1)
        media = self.c.get(v["url"])
        self.assertEqual(media.status_code, 200)
        self.assertEqual(media.data, b"RIFFxxxxWAVE")
        media.close()

    def test_link_plays_original_without_copying(self):
        t = self.mk_track()
        src = self._wav()
        r = self.c.post(f"/api/tracks/{t['id']}/versions/from-paths", json={"paths": [str(src)]})
        self.assertEqual(r.status_code, 201, r.data)
        v = r.get_json()["versions"][0]
        self.assertFalse(v["frozen"])
        self.assertTrue(v["linked"])
        self.assertTrue(v["can_freeze"])
        self.assertEqual(self._copies(), [])
        media = self.c.get(v["url"])
        self.assertEqual(media.status_code, 200)
        self.assertEqual(media.data, b"RIFFLINKWAVE")
        media.close()
        self.assertTrue(src.is_file())

    def test_freeze_copies_and_unfreeze_removes_the_copy(self):
        t = self.mk_track()
        src = self._wav(data=b"RIFFORIGINAL")
        v = self.c.post(f"/api/tracks/{t['id']}/versions/from-paths", json={"paths": [str(src)]}).get_json()["versions"][0]
        frozen = self.c.put(f"/api/versions/{v['id']}/freeze", json={"frozen": True})
        self.assertEqual(frozen.status_code, 200, frozen.data)
        body = frozen.get_json()
        self.assertTrue(body["frozen"])
        self.assertTrue(body["can_unfreeze"])
        self.assertEqual(len(self._copies()), 1)
        src.write_bytes(b"RIFFCHANGED!")
        media = self.c.get(v["url"])
        self.assertEqual(media.data, b"RIFFORIGINAL")
        media.close()

        opened = self.c.put(f"/api/versions/{v['id']}/freeze", json={"frozen": False})
        self.assertEqual(opened.status_code, 200, opened.data)
        self.assertFalse(opened.get_json()["frozen"])
        self.assertEqual(self._copies(), [])
        again = self.c.get(v["url"])
        self.assertEqual(again.data, b"RIFFCHANGED!")
        again.close()
        self.assertTrue(src.is_file())

    def test_unfreeze_refused_when_original_is_gone(self):
        t = self.mk_track()
        src = self._wav()
        v = self.c.post(f"/api/tracks/{t['id']}/versions/from-paths", json={"paths": [str(src)]}).get_json()["versions"][0]
        self.c.put(f"/api/versions/{v['id']}/freeze", json={"frozen": True})
        src.unlink()
        r = self.c.put(f"/api/versions/{v['id']}/freeze", json={"frozen": False})
        self.assertEqual(r.status_code, 400)
        self.assertIn("frozen copy", r.get_json()["error"])
        self.assertEqual(len(self._copies()), 1)
        still = self.c.get(v["url"])
        self.assertEqual(still.status_code, 200)
        still.close()

    def test_delete_linked_version_leaves_the_original(self):
        t = self.mk_track()
        src = self._wav()
        v = self.c.post(f"/api/tracks/{t['id']}/versions/from-paths", json={"paths": [str(src)]}).get_json()["versions"][0]
        deleted = self.c.delete(f"/api/versions/{v['id']}")
        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertTrue(src.is_file())
        self.assertEqual(self._copies(), [])
        undo = deleted.get_json()["undo"]["id"]
        self.assertEqual(self.c.post(f"/api/undo/{undo}").status_code, 200)
        back = self.c.get(f"/api/tracks/{t['id']}").get_json()["versions"][0]
        self.assertTrue(back["linked"])
        played = self.c.get(back["url"])
        self.assertEqual(played.data, b"RIFFLINKWAVE")
        played.close()

    def test_rejects_missing_or_wrong_type(self):
        t = self.mk_track()
        missing = self.c.post(f"/api/tracks/{t['id']}/versions/from-paths", json={"paths": [str(self.tmp / "nope.wav")]})
        self.assertEqual(missing.status_code, 400)
        text = self.tmp / "notes.txt"
        text.write_text("nope", encoding="utf-8")
        bad = self.c.post(f"/api/tracks/{t['id']}/versions/from-paths", json={"paths": [str(text)]})
        self.assertEqual(bad.status_code, 400)

    def test_copy_only_version_cannot_unfreeze(self):
        t = self.mk_track()
        v = self.upload_audio(t["id"])
        r = self.c.put(f"/api/versions/{v['id']}/freeze", json={"frozen": False})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(self._copies()), 1)

    def test_link_original_lets_a_copied_version_unfreeze(self):
        t = self.mk_track()
        src = self._wav(data=b"RIFFxxxxWAVE")
        v = self.upload_audio(t["id"])
        self.assertFalse(v["can_unfreeze"])
        linked = self.c.put(f"/api/versions/{v['id']}/link", json={"path": str(src)})
        self.assertEqual(linked.status_code, 200, linked.data)
        body = linked.get_json()
        self.assertTrue(body["linked"])
        self.assertTrue(body["frozen"])
        self.assertTrue(body["can_unfreeze"])
        self.assertEqual(len(self._copies()), 1)
        opened = self.c.put(f"/api/versions/{v['id']}/freeze", json={"frozen": False})
        self.assertEqual(opened.status_code, 200, opened.data)
        self.assertFalse(opened.get_json()["frozen"])
        self.assertEqual(self._copies(), [])
        media = self.c.get(v["url"])
        self.assertEqual(media.data, b"RIFFxxxxWAVE")
        media.close()
        self.assertTrue(src.is_file())

    def test_link_rejects_a_missing_original(self):
        t = self.mk_track()
        v = self.upload_audio(t["id"])
        r = self.c.put(f"/api/versions/{v['id']}/link", json={"path": str(self.tmp / "nope.wav")})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(self._copies()), 1)


if __name__ == "__main__":
    unittest.main()
