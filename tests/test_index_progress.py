"""RAG indexing exposes live chunk progress for the UI poll."""
import json
from unittest import mock

from tests.helpers import AppCase


class IndexProgress(AppCase):
    def _seed_plugin_manual(self):
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            db.execute(
                "INSERT INTO plugins (name, vendor) VALUES ('ProgPlug', 'Acme')"
            )
            pid = db.execute("SELECT id FROM plugins").fetchone()[0]
            db.execute(
                "INSERT INTO plugin_manuals (plugin_id, filename, original_name, status) "
                "VALUES (?, 'prog.pdf', 'prog.pdf', 'pending')",
                (pid,),
            )
            mid = db.execute("SELECT id FROM plugin_manuals").fetchone()[0]
            db.commit()
            return pid, mid

    def test_progress_updates_during_embed(self):
        pid, mid = self._seed_plugin_manual()
        seen = []

        def fake_embed(settings, texts, on_progress=None):
            # Simulate two batches
            n = len(texts)
            half = max(1, n // 2)
            if on_progress:
                on_progress(half, n)
                seen.append(half)
                on_progress(n, n)
                seen.append(n)
            return [[0.1, 0.2]] * n

        # Long page text → multiple chunks so progress can show N/M mid-run
        pages = [(1, ("hello world " * 400).strip())]
        with self.app.app_context():
            from app.services import manuals as man

            path = man.manuals_dir() / "prog.pdf"
            path.write_bytes(b"%PDF-1.4")

            with mock.patch.object(man, "_extract_pages", return_value=pages):
                with mock.patch.object(man, "_embed_texts", side_effect=fake_embed):
                    with mock.patch("app.services.assistant.load_settings", return_value={
                        "base_url": "http://example.invalid",
                        "embedding_model": "nomic-embed-text",
                        "api_key": "",
                        "model": "x",
                        "enabled": True,
                    }):
                        man.index_manual(mid)

            from app.db import one

            row = one("SELECT * FROM plugin_manuals WHERE id = ?", (mid,))
            self.assertEqual(row["status"], "ready")
            self.assertEqual(row["index_done"], row["chunk_count"])
            self.assertGreater(row["chunk_count"], 1)
            self.assertEqual(seen[-1], row["chunk_count"])
            self.assertGreaterEqual(len(seen), 2)

        # Public API includes progress fields
        r = self.c.get(f"/api/plugins/{pid}/manuals")
        self.assertEqual(r.status_code, 200)
        m = r.get_json()[0]
        self.assertIn("index_done", m)
        self.assertEqual(m["status"], "ready")
        self.assertEqual(m["index_done"], m["chunk_count"])
