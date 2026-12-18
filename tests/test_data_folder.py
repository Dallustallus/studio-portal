"""Data-folder preference (launcher.json) and Settings API."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import AppCase


class LauncherResolve(unittest.TestCase):
    def test_preferred_beats_default(self):
        from app import launcher

        with tempfile.TemporaryDirectory() as tmp:
            appdata = Path(tmp) / "AppData"
            preferred = Path(tmp) / "my-data"
            preferred.mkdir()
            with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}, clear=False):
                os.environ.pop("STUDIO_INSTANCE", None)
                launcher.write_preferred_instance(str(preferred))
                path, src = launcher.resolve_instance()
                self.assertEqual(src, "preferred")
                self.assertEqual(path.resolve(), preferred.resolve())
                launcher.write_preferred_instance(None)


class DataFolderApi(AppCase):
    def test_get_and_put(self):
        with tempfile.TemporaryDirectory() as tmp:
            appdata = Path(tmp) / "AppData"
            nxt = Path(tmp) / "next-instance"
            with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}):
                from app import launcher

                r = self.c.get("/api/data-folder")
                self.assertEqual(r.status_code, 200)
                body = r.get_json()
                self.assertTrue(body["current"])
                self.assertIn("default", body)

                put = self.c.put("/api/data-folder", json={"path": str(nxt)})
                self.assertEqual(put.status_code, 200, put.data)
                self.assertEqual(put.get_json()["preferred"], str(nxt))
                self.assertTrue(nxt.is_dir())
                cfg = json.loads(launcher.launcher_config_path().read_text(encoding="utf-8"))
                self.assertEqual(cfg["instance"], str(nxt))

                cleared = self.c.put("/api/data-folder", json={"path": None})
                self.assertEqual(cleared.status_code, 200)
                self.assertIsNone(cleared.get_json()["preferred"])
