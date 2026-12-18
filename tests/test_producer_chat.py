"""Global producer chat API (mocked embeddings/chat)."""
import json
from unittest import mock

from tests.helpers import AppCase


class ProducerChatApi(AppCase):
    def test_requires_enabled(self):
        r = self.c.post("/api/assistant/chat", json={"question": "What EQ for vocals?"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Enable", r.get_json()["error"])

    def test_chat_with_catalogue_and_manual(self):
        p = self.mk_plugin("Pro-Q 3", "FabFilter")
        self.c.put(
            f"/api/plugins/{p['id']}",
            json={"favourite": True, "description": "Surgical EQ"},
        )
        tr = self.mk_track("Neon")
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            cur = db.execute(
                "INSERT INTO plugin_manuals (plugin_id, filename, original_name, pages, chunk_count, status) "
                "VALUES (?, 'a.pdf', 'ProQ.pdf', 1, 1, 'ready')",
                (p["id"],),
            )
            mid = cur.lastrowid
            db.execute(
                "INSERT INTO manual_chunks (manual_id, plugin_id, page, ord, text, embedding) "
                "VALUES (?, ?, 12, 0, ?, ?)",
                (mid, p["id"], "Use dynamic EQ on vocals to tame sibilance.", json.dumps([1.0, 0.0, 0.0])),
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

        def fake_request(method, url, api_key="", body=None, timeout=8.0):
            if url.endswith("/embeddings"):
                return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
            if url.endswith("/chat/completions"):
                # Ensure track + catalogue reached the prompt
                user = body["messages"][1]["content"]
                self.assertIn("Neon", user)
                self.assertIn("Pro-Q", user)
                return {
                    "choices": [
                        {"message": {"content": "Try dynamic EQ on vocals with Pro-Q [1]."}}
                    ]
                }
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={"question": "EQ for vocals with Pro-Q?", "track_id": tr["id"]},
            )
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertIn("Pro-Q", body["answer"])
        self.assertTrue(body["citations"])
        self.assertEqual(body["citations"][0]["plugin"], "Pro-Q 3")
        self.assertTrue(body["track"])
        self.assertTrue(body["had_manuals"])

    def test_tracks_recent(self):
        self.mk_track("Alpha")
        r = self.c.get("/api/tracks/recent")
        self.assertEqual(r.status_code, 200)
        names = [t["title"] for t in r.get_json()]
        self.assertIn("Alpha", names)

    def test_chat_page(self):
        r = self.c.get("/chat")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Producer chat", r.data)
        self.assertIn(b"chatForm", r.data)
