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

    def _enable_assistant(self):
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

    def test_bounce_question_skips_manuals(self):
        tr = self.mk_track("Midnight")
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            db.execute(
                "INSERT INTO track_audio (track_id, label, filename, original_name, size, "
                "lufs, peak_db, bounce_status, stereo_width, spectral_json) "
                "VALUES (?, 'Mixdown 5', 'x.wav', 'x.wav', 1, -20.7, -5.0, 'ready', 0.03, ?)",
                (tr["id"], json.dumps({"low": 81, "mid": 18, "high": 1})),
            )
            db.commit()
        self._enable_assistant()

        def fake_request(method, url, api_key="", body=None, timeout=8.0):
            if url.endswith("/embeddings"):
                raise AssertionError("bounce questions should not embed / search manuals")
            if url.endswith("/chat/completions"):
                user = body["messages"][1]["content"]
                self.assertIn("Bounce analysis", user)
                self.assertIn("skipped", user.lower())
                self.assertNotIn("Manual excerpts:\n\n[", user)
                return {"choices": [{"message": {"content": "Width looks unusually narrow (general advice)."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={"question": "What looks wrong with this mix analysis?", "track_id": tr["id"]},
            )
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertFalse(body["had_manuals"])
        self.assertEqual(body["citations"], [])

    def test_chat_stream(self):
        self._enable_assistant()

        def fake_stream(settings, system, user):
            yield "Hello "
            yield "stream."

        with mock.patch("app.services.producer_chat.man._chat_stream", fake_stream):
            r = self.c.post("/api/assistant/chat", json={"question": "Hi", "stream": True})
            self.assertEqual(r.status_code, 200, r.data)
            self.assertIn("text/event-stream", r.content_type)
            text = r.get_data(as_text=True)
        self.assertIn('"delta": "Hello "', text)
        self.assertIn('"done": true', text)
        self.assertIn("Hello stream.", text)

    def test_web_search_off_by_default(self):
        self._enable_assistant()

        def fake_request(method, url, api_key="", body=None, timeout=8.0):
            if url.endswith("/embeddings"):
                return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
            if url.endswith("/chat/completions"):
                user = body["messages"][1]["content"]
                system = body["messages"][0]["content"]
                self.assertNotIn("Web results:", user)
                self.assertIn("cannot browse the internet", system)
                return {"choices": [{"message": {"content": "General advice."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.websearch.gather") as gather:
            with mock.patch("app.services.assistant._request_json", fake_request):
                r = self.c.post("/api/assistant/chat", json={"question": "What is LUFS?"})
        self.assertEqual(r.status_code, 200, r.data)
        gather.assert_not_called()
        self.assertFalse(r.get_json().get("had_web"))

    def test_web_search_includes_public_hits(self):
        self.c.put(
            "/api/assistant",
            json={
                "enabled": True,
                "base_url": "http://127.0.0.1:8888/v1",
                "model": "chat",
                "embedding_model": "embed",
                "api_key": "k",
                "web_search": True,
            },
        )

        hits = [{
            "title": "Spotify loudness",
            "url": "https://example.com/lufs",
            "snippet": "Aim near -14 LUFS.",
            "excerpt": "Spotify recommends around -14 LUFS integrated.",
        }]

        def fake_request(method, url, api_key="", body=None, timeout=8.0):
            if url.endswith("/embeddings"):
                return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
            if url.endswith("/chat/completions"):
                user = body["messages"][1]["content"]
                system = body["messages"][0]["content"]
                self.assertIn("Web results:", user)
                self.assertIn("https://example.com/lufs", user)
                self.assertIn("-14 LUFS", user)
                self.assertIn("Web results may be included", system)
                self.assertNotIn("cannot browse the internet", system)
                return {"choices": [{"message": {"content": "Streaming targets are often near -14 LUFS [1]."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.websearch.gather", return_value=hits):
            with mock.patch("app.services.assistant._request_json", fake_request):
                r = self.c.post("/api/assistant/chat", json={"question": "What LUFS for Spotify?"})
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertTrue(body["had_web"])
        self.assertEqual(body["citations"][-1]["url"], "https://example.com/lufs")
        self.assertEqual(body["citations"][-1]["plugin"], "Web")
