"""Path-based import / image helpers used by the desktop app."""
import io
import tempfile
import unittest
from pathlib import Path

from tests.helpers import AppCase


class DesktopPathApis(AppCase):
    def test_import_from_path(self):
        from tests.helpers import REPORT
        if not REPORT.exists():
            self.skipTest("sample report not present")
        # Reuse two lines from the real Cubase report so column offsets match.
        lines = REPORT.read_text(encoding="utf-8", errors="replace").splitlines()
        title_i = next(i for i, l in enumerate(lines) if l.strip() == "VST3 Plug-ins")
        header_i = next(i for i in range(title_i, len(lines)) if lines[i].startswith("Name"))
        sample = "\n".join([lines[title_i], "", lines[header_i], lines[header_i + 1], ""])
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(sample)
            path = f.name
        try:
            r = self.c.post("/api/plugins/import-from-path?mode=apply", json={"path": path})
            self.assertEqual(r.status_code, 200, r.data)
            body = r.get_json()
            self.assertGreaterEqual(body["added"], 1)
            self.assertTrue(self.c.get("/api/plugins").get_json())
        finally:
            Path(path).unlink(missing_ok=True)

    def test_import_from_path_missing(self):
        r = self.c.post("/api/plugins/import-from-path", json={"path": "C:\\no\\such\\report.txt"})
        self.assertEqual(r.status_code, 400)

    def test_scan_and_images_from_paths(self):
        folder = Path(tempfile.mkdtemp(prefix="studio-imgs-"))
        try:
            img = folder / "Acme Path EQ.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
            (folder / "notes.txt").write_text("ignore", encoding="utf-8")
            scanned = self.c.post("/api/plugins/scan-image-folder", json={"folder": str(folder)})
            self.assertEqual(scanned.status_code, 200, scanned.data)
            files = scanned.get_json()["files"]
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0]["name"], "Acme Path EQ.png")

            p = self.mk_plugin(name="Path EQ", vendor="Acme")
            r = self.c.post(f"/api/plugins/{p['id']}/images/from-paths", json={"paths": [files[0]["path"]]})
            self.assertEqual(r.status_code, 200, r.data)
            self.assertEqual(len(r.get_json()["images"]), 1)

            media = self.c.get("/api/local-media", query_string={"path": str(img)})
            self.assertEqual(media.status_code, 200)
        finally:
            import shutil
            shutil.rmtree(folder, ignore_errors=True)

    def test_local_media_rejects_non_image(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("nope")
            path = f.name
        try:
            r = self.c.get("/api/local-media", query_string={"path": path})
            self.assertEqual(r.status_code, 404)
        finally:
            Path(path).unlink(missing_ok=True)

    def test_cubase_mtime(self):
        with tempfile.NamedTemporaryFile("wb", suffix=".cpr", delete=False) as f:
            f.write(b"RIF2fake")
            path = f.name
        try:
            r = self.c.get("/api/cubase-mtime", query_string={"path": path})
            self.assertEqual(r.status_code, 200)
            body = r.get_json()
            self.assertTrue(body["exists"])
            self.assertRegex(body["modified"], r"^\d{4}-\d{2}-\d{2}$")
            missing = self.c.get("/api/cubase-mtime", query_string={"path": "C:\\no\\such.cpr"})
            self.assertFalse(missing.get_json()["exists"])
        finally:
            Path(path).unlink(missing_ok=True)

    def test_path_apis_refuse_lan_clients(self):
        r = self.c.get(
            "/api/cubase-mtime",
            query_string={"path": "C:\\no\\such.cpr"},
            environ_base={"REMOTE_ADDR": "192.168.0.20"},
        )
        self.assertEqual(r.status_code, 403)

    def test_bridge_reveal_allows_known_paths_only(self):
        known = Path(self.app.instance_path) / "studio.db"
        outsider = Path(tempfile.mkdtemp(prefix="studio-out-")) / "secret.txt"
        outsider.write_text("nope", encoding="utf-8")
        try:
            with self.app.app_context():
                from app.services.bridge_paths import allowed_open, allowed_reveal

                self.assertEqual(allowed_reveal(str(known)), known.resolve())
                self.assertIsNone(allowed_reveal(str(outsider)))
                self.assertIsNone(allowed_open(str(outsider)))
        finally:
            outsider.unlink(missing_ok=True)
            outsider.parent.rmdir()
