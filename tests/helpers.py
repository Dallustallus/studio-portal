"""Shared test setup: every test gets a brand-new instance folder (database + uploads) in a temp dir."""
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
REPORT = ROOT / "ideas" / "Plug-in report.txt"


class AppCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="studio-test-", dir="/dev/shm" if os.path.isdir("/dev/shm") else None))
        os.environ["STUDIO_INSTANCE"] = str(self.tmp)
        os.environ["STUDIO_NO_SCHEDULER"] = "1"
        from app import create_app
        self.app = create_app()
        self.c = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # small conveniences
    def post(self, url, **kw):
        r = self.c.post(url, **kw)
        return r

    def mk_plugin(self, name="Test EQ", vendor="Acme", **extra):
        r = self.c.post("/api/plugins", json={"name": name, "vendor": vendor, **extra})
        self.assertEqual(r.status_code, 201, r.data)
        return r.get_json()

    def mk_track(self, title="Song", project_id=None):
        r = self.c.post("/api/tracks", json={"title": title, "project_id": project_id})
        self.assertEqual(r.status_code, 201, r.data)
        return r.get_json()

    def mk_project(self, name="Album"):
        r = self.c.post("/api/projects", json={"name": name})
        self.assertEqual(r.status_code, 201, r.data)
        return r.get_json()

    def upload_audio(self, tid, name="mix.wav", label="Mix v1", content=b"RIFFxxxxWAVE"):
        r = self.c.post(f"/api/tracks/{tid}/versions", data={"file": (io.BytesIO(content), name), "label": label},
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 201, r.data)
        return r.get_json()

    def upload_image(self, pid, name="shot.png"):
        r = self.c.post(f"/api/plugins/{pid}/images", data={"files": (io.BytesIO(b"\x89PNG\r\n"), name)},
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.data)
        return r.get_json()
