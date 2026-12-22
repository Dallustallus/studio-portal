"""Studio-wide manuals (Cubase / mastering) for producer chat RAG."""
import io
import json
from unittest import mock

from tests.helpers import AppCase


class StudioManualsApi(AppCase):
    def test_list_empty(self):
        r = self.c.get("/api/studio-manuals")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["manuals"], [])
        self.assertIn("cubase", body["categories"])
        self.assertIn("mastering", body["categories"])

    def test_upload_rejects_non_pdf(self):
        r = self.c.post(
            "/api/studio-manuals",
            data={"file": (io.BytesIO(b"x"), "notes.txt"), "category": "cubase"},
            content_type="multipart/form-data",
        )
        self.assertEqual(r.status_code, 400)

    def test_producer_chat_uses_studio_chunk(self):
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            cur = db.execute(
                "INSERT INTO studio_manuals (category, filename, original_name, pages, chunk_count, status) "
                "VALUES ('mastering', 'm.pdf', 'Mastering.pdf', 1, 1, 'ready')"
            )
            mid = cur.lastrowid
            db.execute(
                "INSERT INTO studio_chunks (manual_id, page, ord, text, embedding) VALUES (?, 5, 0, ?, ?)",
                (mid, "Leave 1 dB true-peak headroom for streaming.", json.dumps([1.0, 0.0, 0.0])),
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
                user = body["messages"][1]["content"]
                self.assertIn("Mastering", user)
                self.assertIn("true-peak", user)
                return {"choices": [{"message": {"content": "Leave about 1 dBTP headroom [1]."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={"question": "What does the mastering manual say about true peak headroom?"},
            )
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertTrue(body["citations"])
        self.assertEqual(body["citations"][0]["plugin"], "Mastering")
        self.assertTrue(body["had_manuals"])

    def test_lexical_rank_beats_equal_embeddings(self):
        from app.services.manuals import rank_chunks

        chunks = [
            {
                "page": 62,
                "text": "When professional-standard mixes are involved, handing the files to the mastering engineer is enough.",
                "embedding": json.dumps([1.0, 0.0, 0.0]),
                "manual_name": "Art.pdf",
            },
            {
                "page": 38,
                "text": "True peak is higher than sample peak because intersample peaks appear between samples.",
                "embedding": json.dumps([1.0, 0.0, 0.0]),
                "manual_name": "Ozone.pdf",
            },
        ]
        top = rank_chunks(
            "What is the difference between true peak and sample peak when mastering?",
            [1.0, 0.0, 0.0],
            chunks,
            limit=2,
            floor=0.08,
        )
        self.assertEqual(top[0]["page"], 38)
        self.assertIn("True peak", top[0]["text"])

    def test_named_plugin_control_beats_intro_page(self):
        from app.services.manuals import rank_chunks

        chunks = [
            {
                "page": 7,
                "text": "ELEFLOW listens to your track. A separate control path tells the effect how its sound should change.",
                "embedding": json.dumps([0.9, 0.1, 0.0]),
                "manual_name": "ELEFLOW_User_Manual.pdf",
                "plugin_name": "ELEFLOW",
            },
            {
                "page": 36,
                "text": "ELEFLOW / 1.0.0 EFFECTS\nFilter and resonance\nLow-pass keeps the low end and high-pass keeps the upper range.",
                "embedding": json.dumps([0.4, 0.6, 0.0]),
                "manual_name": "ELEFLOW_User_Manual.pdf",
                "plugin_name": "ELEFLOW",
            },
        ]
        top = rank_chunks(
            "What does the ELEFLOW filter do?",
            [1.0, 0.0, 0.0],
            chunks,
            limit=2,
            floor=0.05,
        )
        self.assertEqual(top[0]["page"], 36)

    def test_delete(self):
        with self.app.app_context():
            from pathlib import Path
            from app.db import get_db

            db = get_db()
            dest = Path(self.app.config["UPLOAD_DIR"]) / "manuals"
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "studio-x.pdf").write_bytes(b"%PDF")
            cur = db.execute(
                "INSERT INTO studio_manuals (category, filename, original_name, status) "
                "VALUES ('cubase', 'studio-x.pdf', 'Cubase.pdf', 'ready')"
            )
            mid = cur.lastrowid
            db.commit()

        r = self.c.delete(f"/api/studio-manuals/{mid}")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.c.get("/api/studio-manuals").get_json()["manuals"], [])
