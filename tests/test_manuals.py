"""Plug-in manuals + Ask this plug-in (mocked embeddings/chat)."""
import io
import json
import unittest
from unittest import mock

from tests.helpers import AppCase


def _fake_pdf_bytes():
    """Minimal PDF with extractable text via pypdf when available; otherwise skip upload tests."""
    try:
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

        # Prefer a tiny real PDF written by reportlab-free approach: use pypdf blank + skip extract
    except ImportError:
        return None
    # Build a one-page PDF using pypdf's blank page — extract_text may be empty.
    # For indexing tests we bypass PDF and insert chunks directly.
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


class ManualsApi(AppCase):
    def setUp(self):
        super().setUp()
        self.p = self.mk_plugin("Test Verb", "Acme")

    def test_list_empty(self):
        r = self.c.get(f"/api/plugins/{self.p['id']}/manuals")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json(), [])

    def test_ask_requires_enable_and_manual(self):
        r = self.c.post(f"/api/plugins/{self.p['id']}/ask", json={"question": "How?"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Enable", r.get_json()["error"])

        self.c.put(
            "/api/assistant",
            json={
                "enabled": True,
                "base_url": "http://127.0.0.1:8888/v1",
                "model": "chat",
                "embedding_model": "embed",
                "api_key": "",
            },
        )
        r2 = self.c.post(f"/api/plugins/{self.p['id']}/ask", json={"question": "How?"})
        self.assertEqual(r2.status_code, 400)
        self.assertIn("manual", r2.get_json()["error"].lower())

    def test_ask_with_chunks(self):
        # Seed a ready manual + chunk without PDF/indexing
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            cur = db.execute(
                "INSERT INTO plugin_manuals (plugin_id, filename, original_name, pages, chunk_count, status) "
                "VALUES (?, 'x.pdf', 'Manual.pdf', 1, 1, 'ready')",
                (self.p["id"],),
            )
            mid = cur.lastrowid
            emb = [1.0, 0.0, 0.0]
            db.execute(
                "INSERT INTO manual_chunks (manual_id, plugin_id, page, ord, text, embedding) "
                "VALUES (?, ?, 3, 0, ?, ?)",
                (mid, self.p["id"], "Set the Mix knob to 30% for a short plate.", json.dumps(emb)),
            )
            db.commit()

        self.c.put(
            "/api/assistant",
            json={
                "enabled": True,
                "base_url": "http://127.0.0.1:8888/v1",
                "model": "chat",
                "embedding_model": "embed",
                "api_key": "k",
            },
        )

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
            if url.endswith("/chat/completions"):
                return {
                    "choices": [
                        {
                            "message": {
                                "content": "Use Mix at 30% for a short plate [1].",
                            }
                        }
                    ]
                }
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                f"/api/plugins/{self.p['id']}/ask",
                json={"question": "Where should Mix be for a short plate?"},
            )
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertIn("30%", body["answer"])
        self.assertTrue(body["citations"])
        self.assertEqual(body["citations"][0]["page"], 3)
        self.assertFalse(body["unsourced"])

    def test_upload_rejects_non_pdf(self):
        r = self.c.post(
            f"/api/plugins/{self.p['id']}/manuals",
            data={"file": (io.BytesIO(b"not a pdf"), "notes.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r.status_code, 400)

    def test_delete_manual(self):
        with self.app.app_context():
            from app.db import get_db
            from pathlib import Path

            db = get_db()
            dest = Path(self.app.config["UPLOAD_DIR"]) / "manuals"
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "gone.pdf").write_bytes(b"%PDF-1.4")
            cur = db.execute(
                "INSERT INTO plugin_manuals (plugin_id, filename, original_name, status) "
                "VALUES (?, 'gone.pdf', 'Gone.pdf', 'ready')",
                (self.p["id"],),
            )
            mid = cur.lastrowid
            db.commit()

        r = self.c.delete(f"/api/plugin-manuals/{mid}")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.get_json().get("undo"))
        self.assertEqual(self.c.get(f"/api/plugins/{self.p['id']}/manuals").get_json(), [])


class ChunkHelpers(unittest.TestCase):
    def test_chunk_pages(self):
        from app.services import manuals as m

        pages = [(1, "a" * 50), (2, "b" * (m.CHUNK_CHARS + 100))]
        chunks = m._chunk_pages(pages)
        self.assertEqual(chunks[0]["page"], 1)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(all(c["text"] for c in chunks))
