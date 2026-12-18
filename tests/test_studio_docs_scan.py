"""Recursive studio docs folder scan + category inference."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import AppCase


class InferCategory(unittest.TestCase):
    def test_subfolder_names(self):
        from app.services import studio_manuals as sm

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(sm.infer_category(root, root / "Cubase" / "op.pdf"), "cubase")
            self.assertEqual(sm.infer_category(root, root / "Mastering" / "guide.pdf"), "mastering")
            self.assertEqual(sm.infer_category(root, root / "Mixing" / "bus.pdf"), "mixing")
            self.assertEqual(sm.infer_category(root, root / "other" / "x.pdf"), "general")
            self.assertEqual(sm.infer_category(root, root / "Cubase" / "v14" / "manual.pdf"), "cubase")


class StudioDocsScan(AppCase):
    def test_scan_recursive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Mastering").mkdir()
            (root / "Cubase" / "v14").mkdir(parents=True)
            # Minimal PDF bytes — indexing will fail extract; we mock index
            for rel in ("Mastering/loud.pdf", "Cubase/v14/op.pdf", "loose.pdf"):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"%PDF-1.4 minimal")

            self.c.put("/api/studio-docs", json={"folder": str(root), "watch": True})

            with mock.patch("app.services.studio_manuals.schedule_index"):
                with mock.patch("app.services.manuals.pypdf_available", return_value=True):
                    r = self.c.post("/api/studio-docs/scan")
            self.assertEqual(r.status_code, 200, r.data)
            body = r.get_json()
            self.assertEqual(body["added"], 3)
            manuals = body["manuals"]
            by_name = {m["original_name"]: m for m in manuals}
            self.assertEqual(by_name["loud.pdf"]["category"], "mastering")
            self.assertEqual(by_name["op.pdf"]["category"], "cubase")
            self.assertEqual(by_name["loose.pdf"]["category"], "general")
            self.assertTrue(by_name["loud.pdf"]["watched"])

    def test_retag(self):
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            cur = db.execute(
                "INSERT INTO studio_manuals (category, filename, original_name, status) "
                "VALUES ('general', 'x.pdf', 'X.pdf', 'ready')"
            )
            mid = cur.lastrowid
            db.commit()

        r = self.c.put(f"/api/studio-manuals/{mid}", json={"category": "mastering"})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.get_json()["category"], "mastering")
