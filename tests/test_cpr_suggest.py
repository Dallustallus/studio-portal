"""Suggest plug-ins from Cubase .cpr bytes / API."""
import tempfile
import unittest
from pathlib import Path

from tests.helpers import AppCase


class CprSuggestUnit(unittest.TestCase):
    def test_finds_name_and_json_product(self):
        from app.services import cpr

        plugins = [
            {"id": 1, "name": "ValhallaShimmer", "vendor": "Valhalla DSP"},
            {"id": 2, "name": "Serum 2", "vendor": "Xfer Records"},
            {"id": 3, "name": "Pro-Q 3", "vendor": "FabFilter"},
        ]
        raw = (
            b"RIF2xxxxNUND"
            b"FX 01-ValhallaShimmer\x00padding\x00"
            b'{"component":"processor","product":"Serum2","vendor":"Xfer Records","version":10}'
            b"unrelated WAVES tag noise"
        )
        hits = cpr.suggest_from_bytes(raw, plugins)
        ids = {h["id"] for h in hits}
        self.assertIn(1, ids)
        self.assertIn(2, ids)
        self.assertNotIn(3, ids)

    def test_excludes_already_logged(self):
        from app.services import cpr

        plugins = [{"id": 1, "name": "ValhallaShimmer", "vendor": "Valhalla DSP"}]
        raw = b"ValhallaShimmer in project"
        self.assertEqual(cpr.suggest_from_bytes(raw, plugins, exclude_ids={1}), [])


class CprSuggestApi(AppCase):
    def test_suggest_endpoint(self):
        p = self.mk_plugin(name="ValhallaShimmer", vendor="Valhalla DSP")
        t = self.mk_track("Song")
        with tempfile.NamedTemporaryFile("wb", suffix=".cpr", delete=False) as f:
            f.write(b"RIF2 header ValhallaShimmer footer")
            path = f.name
        try:
            self.c.put(f"/api/tracks/{t['id']}", json={"cubase_path": path})
            r = self.c.post(f"/api/tracks/{t['id']}/suggest-plugins", json={})
            self.assertEqual(r.status_code, 200, r.data)
            body = r.get_json()
            self.assertTrue(any(s["id"] == p["id"] for s in body["suggestions"]))
        finally:
            Path(path).unlink(missing_ok=True)

    def test_suggest_missing_file(self):
        t = self.mk_track("Song")
        r = self.c.post(f"/api/tracks/{t['id']}/suggest-plugins", json={"path": "C:\\no\\file.cpr"})
        self.assertEqual(r.status_code, 400)
