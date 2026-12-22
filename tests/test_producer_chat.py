"""Global producer chat API (mocked embeddings/chat)."""
import json
import unittest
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

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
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

    def test_chat_includes_track_genre(self):
        tr = self.mk_track("Neon")
        self.c.put(f"/api/tracks/{tr['id']}", json={"genre": "Techno", "bpm": 128})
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
        seen = {}

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
            if url.endswith("/chat/completions"):
                seen["user"] = body["messages"][1]["content"]
                return {"choices": [{"message": {"content": "Keep the kick tight (general advice)."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={"question": "How should I approach the low end?", "track_id": tr["id"]},
            )
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("Genre: Techno", seen.get("user", ""))
        self.assertIn("BPM: 128", seen.get("user", ""))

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
        self.assertIn(b"chatTrackQ", r.data)
        self.assertIn(b"chatNew", r.data)
        self.assertIn(b"chatModelList", r.data)
        self.assertNotIn(b"chatTrackLbl", r.data)
        self.assertNotIn(b"<select class=\"input\" id=\"chatTrack\">", r.data)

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
                "lufs, peak_db, bounce_status, stereo_width, stereo_corr, spectral_json, "
                "bands_json, clip_count, clip_pct) "
                "VALUES (?, 'Mixdown 5', 'x.wav', 'x.wav', 1, -20.7, -5.0, 'ready', 0.03, 0.12, ?, ?, 4, 0.002)",
                (
                    tr["id"],
                    json.dumps({"low": 81, "mid": 18, "high": 1}),
                    json.dumps({
                        "sub": 40, "bass": 41, "low_mid": 10, "mid": 6,
                        "presence": 2, "high": 1, "air": 0,
                    }),
                ),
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
                "web_search": True,
            },
        )

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                raise AssertionError("bounce questions should not embed / search manuals")
            if url.endswith("/chat/completions"):
                user = body["messages"][1]["content"]
                self.assertIn("Bounce analysis", user)
                self.assertIn("stereo correlation +0.12", user)
                self.assertIn("clipped samples 4", user)
                self.assertIn("7-band linear-power spectrum", user)
                self.assertIn("crest/PLR", user)
                self.assertIn("Reading notes:", user)
                self.assertIn("not almost mono", user)
                system = body["messages"][0]["content"]
                self.assertIn("linear power", system)
                self.assertIn("typical centred stereo master", system)
                self.assertIn("Never write the placeholder [n]", system)
                self.assertIn("skipped", user.lower())
                self.assertNotIn("Manual excerpts:\n\n[", user)
                self.assertNotIn("Web results:", user)
                return {"choices": [{"message": {"content": "Width looks unusually narrow (general advice)."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.websearch.gather") as gather:
            with mock.patch("app.services.assistant._request_json", fake_request):
                r = self.c.post(
                    "/api/assistant/chat",
                    json={"question": "Master review of this bounce?", "track_id": tr["id"]},
                )
        self.assertEqual(r.status_code, 200, r.data)
        gather.assert_not_called()
        body = r.get_json()
        self.assertFalse(body["had_manuals"])
        self.assertFalse(body["had_web"])
        self.assertEqual(body["citations"], [])

    def test_chat_includes_bounce_sections(self):
        tr = self.mk_track("Midnight")
        sections = [
            {
                "start": 0.0, "end": 32.0, "level_db": -6.5,
                "stereo_width": 0.08, "stereo_corr": 0.82,
                "bands": {"sub": 30, "bass": 40, "low_mid": 12, "mid": 10, "presence": 5, "high": 2, "air": 1},
                "curve": {
                    "fmin": 30.0, "fmax": 16000.0,
                    "db": [0.0, -1.2, -2.4, -3.6, -4.8, -6.0, -7.2, -8.4,
                           -9.6, -10.8, -12.0, -13.2, -14.4, -15.6, -16.8, -18.0],
                },
                "clip_count": 0,
            },
            {
                "start": 32.0, "end": 64.0, "level_db": 0.0,
                "stereo_width": 0.14, "stereo_corr": 0.74,
                "bands": {"sub": 28, "bass": 36, "low_mid": 12, "mid": 12, "presence": 7, "high": 3, "air": 2},
                "curve": {
                    "fmin": 30.0, "fmax": 16000.0,
                    "db": [-8.0, -6.0, -4.0, -2.0, 0.0, -1.0, -2.0, -3.0,
                           -4.0, -5.0, -6.0, -7.0, -8.0, -9.0, -10.0, -11.0],
                },
                "clip_count": 1,
            },
        ]
        whole_curve = {
            "fmin": 30.0,
            "fmax": 16000.0,
            "db": [round(-0.4 * i, 1) for i in range(48)],
        }
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            db.execute(
                "INSERT INTO track_audio (track_id, label, filename, original_name, size, "
                "lufs, peak_db, bounce_status, stereo_width, stereo_corr, spectral_json, "
                "bands_json, curve_json, sections_json, clip_count, clip_pct) "
                "VALUES (?, 'Mixdown 5', 'x.wav', 'x.wav', 1, -18.0, -4.0, 'ready', 0.11, 0.78, ?, ?, ?, ?, 1, 0.001)",
                (
                    tr["id"],
                    json.dumps({"low": 78, "mid": 20, "high": 2}),
                    json.dumps({
                        "sub": 29, "bass": 38, "low_mid": 12, "mid": 11,
                        "presence": 6, "high": 3, "air": 1,
                    }),
                    json.dumps(whole_curve),
                    json.dumps(sections),
                ),
            )
            db.commit()
        self._enable_assistant()

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                raise AssertionError("bounce questions should not embed / search manuals")
            if url.endswith("/chat/completions"):
                user = body["messages"][1]["content"]
                self.assertIn("timed sections follow", user)
                self.assertIn("Section 0.0–32.0s", user)
                self.assertIn("level -6.5 dB vs loudest section", user)
                self.assertIn("Section 32.0–64.0s", user)
                self.assertIn("not LUFS", user)
                self.assertIn("whole-song spectrum 48 log bins", user)
                self.assertIn("spectrum 16 log bins", user)
                self.assertIn("dB vs that curve’s peak", user)
                self.assertIn("Hz +0.0", user)
                system = body["messages"][0]["content"]
                self.assertIn("relative to the loudest section", system)
                self.assertIn("peak bin", system)
                return {"choices": [{"message": {"content": "The later section is louder (general advice)."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={"question": "How does this mix develop?", "track_id": tr["id"]},
            )
        self.assertEqual(r.status_code, 200, r.data)

    def test_chat_includes_ab_comparison(self):
        tr = self.mk_track("Midnight")
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            db.execute(
                "INSERT INTO track_audio (track_id, label, filename, original_name, size, "
                "lufs, peak_db, bounce_status, stereo_width, stereo_corr, bands_json, curve_json) "
                "VALUES (?, 'Mixdown 5', 'a.wav', 'a.wav', 1, -20.7, -5.0, 'ready', 0.03, 0.93, ?, ?)",
                (
                    tr["id"],
                    json.dumps({"sub": 40, "bass": 41, "low_mid": 10, "mid": 6, "presence": 2, "high": 1, "air": 0}),
                    json.dumps({"fmin": 30, "fmax": 16000, "db": [0, -1, -2, -3, -4, -5, -6, -7]}),
                ),
            )
            a_id = db.execute("SELECT id FROM track_audio WHERE label='Mixdown 5'").fetchone()[0]
            db.execute(
                "INSERT INTO track_audio (track_id, label, filename, original_name, size, "
                "lufs, peak_db, bounce_status, stereo_width, stereo_corr, bands_json, curve_json) "
                "VALUES (?, 'Mastered 4', 'b.wav', 'b.wav', 1, -11.7, -0.7, 'ready', 0.08, 0.88, ?, ?)",
                (
                    tr["id"],
                    json.dumps({"sub": 36, "bass": 38, "low_mid": 12, "mid": 8, "presence": 4, "high": 2, "air": 0}),
                    json.dumps({"fmin": 30, "fmax": 16000, "db": [0, -1, -2, -3, -8, -5, -6, -7]}),
                ),
            )
            b_id = db.execute("SELECT id FROM track_audio WHERE label='Mastered 4'").fetchone()[0]
            db.commit()
        self._enable_assistant()

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                raise AssertionError("compare questions should not embed / search manuals")
            if url.endswith("/chat/completions"):
                user = body["messages"][1]["content"]
                self.assertIn("Audio version: Mixdown 5", user)
                self.assertIn("Compared audio version: Mastered 4", user)
                self.assertIn("Deltas are B minus A", user)
                self.assertIn("loudness +9.0 LU", user)
                self.assertIn("Do not declare either version better", user)
                system = body["messages"][0]["content"]
                self.assertIn("Do not declare either version better", system)
                return {"choices": [{"message": {"content": "The master is louder and a little wider (general advice)."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={
                    "question": "How do these two versions differ?",
                    "track_id": tr["id"],
                    "version_id": a_id,
                    "compare_id": b_id,
                },
            )
        self.assertEqual(r.status_code, 200, r.data)

    def test_chat_uses_asked_audio_version(self):
        tr = self.mk_track("Midnight")
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            db.execute(
                "INSERT INTO track_audio (track_id, label, filename, original_name, size, "
                "lufs, peak_db, bounce_status, stereo_width, spectral_json) "
                "VALUES (?, 'Mastered 4', 'a.wav', 'a.wav', 1, -11.7, -0.7, 'ready', 0.08, ?)",
                (tr["id"], json.dumps({"low": 76, "mid": 22, "high": 2})),
            )
            master_id = db.execute("SELECT id FROM track_audio WHERE label = 'Mastered 4'").fetchone()[0]
            db.execute(
                "INSERT INTO track_audio (track_id, label, filename, original_name, size, "
                "lufs, peak_db, bounce_status, stereo_width, spectral_json) "
                "VALUES (?, 'Mixdown 5', 'b.wav', 'b.wav', 1, -20.7, -5.0, 'ready', 0.03, ?)",
                (tr["id"], json.dumps({"low": 81, "mid": 18, "high": 1})),
            )
            db.commit()
        self._enable_assistant()

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                raise AssertionError("bounce questions should not embed / search manuals")
            if url.endswith("/chat/completions"):
                user = body["messages"][1]["content"]
                self.assertIn("Audio version: Mastered 4", user)
                self.assertNotIn("Audio version: Mixdown 5", user)
                self.assertIn("loudness -11.7 LUFS", user)
                return {"choices": [{"message": {"content": "Master looks punchy (general advice)."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={
                    "question": "What looks wrong with this mix analysis?",
                    "track_id": tr["id"],
                    "version_id": master_id,
                },
            )
        self.assertEqual(r.status_code, 200, r.data)

    def test_chat_stream(self):
        self._enable_assistant()

        def fake_stream(settings, system, user, history=None):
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

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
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

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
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

    def test_unused_web_citations_are_hidden(self):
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
            "title": 'is too wide | Meaning, Grammar Guide',
            "url": "https://ludwig.guru/s/is+too+wide",
            "snippet": "grammar",
            "excerpt": "grammar",
        }]

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
            if url.endswith("/chat/completions"):
                return {"choices": [{"message": {"content": "Check mono compatibility by ear (general advice)."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.websearch.gather", return_value=hits):
            with mock.patch("app.services.assistant._request_json", fake_request):
                r = self.c.post("/api/assistant/chat", json={"question": "Is the stereo image typical?"})
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertTrue(body["unsourced"])
        self.assertEqual(body["citations"], [])

    def test_mix_question_skips_manuals_but_can_use_web(self):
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
            "title": "Stereo Width: How Wide Is Too Wide?",
            "url": "https://example.com/width",
            "snippet": "A wide mix can collapse in mono.",
            "excerpt": "Check correlation and mono fold-down before widening a mix.",
        }]

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                raise AssertionError("mix diagnosis should not search manuals")
            if url.endswith("/chat/completions"):
                user = body["messages"][1]["content"]
                self.assertIn("skipped", user.lower())
                self.assertIn("https://example.com/width", user)
                self.assertNotIn("Manual excerpts:\n\n[", user)
                return {
                    "choices": [{
                        "message": {
                            "content": "The numbered excerpts [1]–[8] are unrelated. Check mono fold-down [1]."
                        }
                    }]
                }
            raise AssertionError(url)

        with mock.patch("app.services.websearch.gather", return_value=hits) as gather:
            with mock.patch("app.services.assistant._request_json", fake_request):
                r = self.c.post("/api/assistant/chat", json={"question": "is the mix too wide"})
        self.assertEqual(r.status_code, 200, r.data)
        gather.assert_called_once()
        body = r.get_json()
        self.assertFalse(body["had_manuals"])
        self.assertTrue(body["had_web"])
        self.assertEqual([c["n"] for c in body["citations"]], [1])
        self.assertEqual(body["citations"][0]["url"], "https://example.com/width")

    def test_chat_uses_selected_provider(self):
        self.c.put(
            "/api/assistant",
            json={
                "enabled": True,
                "providers": [
                    {
                        "id": "local",
                        "name": "Local LLM",
                        "kind": "local",
                        "base_url": "http://127.0.0.1:8888/v1",
                        "model": "local-chat",
                        "embedding_model": "embed",
                        "api_key": "k",
                    },
                    {
                        "id": "openai",
                        "name": "OpenAI",
                        "kind": "cloud",
                        "base_url": "https://api.openai.com/v1",
                        "model": "gpt-4o-mini",
                        "api_key": "sk-cloud",
                    },
                ],
                "embedding_provider_id": "local",
                "active_chat_id": "local",
            },
        )
        seen = {}

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                seen["embed_url"] = url
                seen["embed_key"] = api_key
                return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
            if url.endswith("/chat/completions"):
                seen["chat_url"] = url
                seen["chat_key"] = api_key
                seen["model"] = (body or {}).get("model")
                return {"choices": [{"message": {"content": "Cloud reply (general advice)."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={"question": "What EQ for vocals?", "provider_id": "openai"},
            )
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("api.openai.com", seen.get("chat_url", ""))
        self.assertEqual(seen.get("model"), "gpt-4o-mini")
        self.assertEqual(seen.get("chat_key"), "sk-cloud")

    def test_chat_uses_native_anthropic_messages(self):
        self.c.put(
            "/api/assistant",
            json={
                "enabled": True,
                "providers": [
                    {
                        "id": "local",
                        "name": "Local LLM",
                        "kind": "local",
                        "base_url": "http://127.0.0.1:8888/v1",
                        "model": "local-chat",
                        "embedding_model": "embed",
                        "api_key": "k",
                    },
                    {
                        "id": "anthropic",
                        "name": "Anthropic",
                        "kind": "cloud",
                        "api": "anthropic",
                        "base_url": "https://api.anthropic.com/v1",
                        "model": "claude-sonnet-4-5",
                        "api_key": "sk-ant-cloud",
                    },
                ],
                "embedding_provider_id": "local",
                "active_chat_id": "local",
            },
        )
        seen = {}

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                seen["embed_url"] = url
                return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
            if url.endswith("/messages"):
                seen["chat_url"] = url
                seen["chat_key"] = api_key
                seen["api"] = api
                seen["body"] = body or {}
                return {"content": [{"type": "text", "text": "Claude reply (general advice)."}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={"question": "What EQ for vocals?", "provider_id": "anthropic"},
            )
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("api.anthropic.com", seen.get("chat_url", ""))
        self.assertTrue(seen.get("chat_url", "").endswith("/messages"))
        self.assertEqual(seen.get("api"), "anthropic")
        self.assertEqual(seen.get("chat_key"), "sk-ant-cloud")
        self.assertEqual(seen.get("body", {}).get("model"), "claude-sonnet-4-5")
        self.assertIn("system", seen.get("body", {}))
        self.assertNotIn("temperature", seen.get("body", {}))
        self.assertEqual(seen.get("body", {}).get("messages", [{}])[0].get("role"), "user")
        if seen.get("embed_url"):
            self.assertIn("127.0.0.1:8888", seen["embed_url"])

    def test_followup_sends_prior_turns(self):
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
        seen = {}

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
            if url.endswith("/chat/completions"):
                seen["messages"] = (body or {}).get("messages") or []
                return {"choices": [{"message": {"content": "Check the hats against the last review (general advice)."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={
                    "question": "What about the hats?",
                    "history": [
                        {"role": "user", "text": "Review this master."},
                        {"role": "assistant", "text": "The top end is light."},
                        {"role": "user", "text": "unanswered leftover"},
                    ],
                },
            )
        self.assertEqual(r.status_code, 200, r.data)
        msgs = seen.get("messages") or []
        self.assertEqual(msgs[0]["role"], "system")
        self.assertEqual(msgs[1], {"role": "user", "content": "Review this master."})
        self.assertEqual(msgs[2], {"role": "assistant", "content": "The top end is light."})
        self.assertEqual(msgs[-1]["role"], "user")
        self.assertIn("What about the hats?", msgs[-1]["content"])
        self.assertNotIn("unanswered leftover", json.dumps(msgs))


    def test_catalogue_shortlist_uses_tags_usage_and_favourites(self):
        multi = self.mk_plugin("Pro-MB", "FabFilter")
        eq = self.mk_plugin("Pro-Q 3", "FabFilter")
        verb = self.mk_plugin("ValhallaRoom", "Valhalla DSP")
        self.c.put(
            f"/api/plugins/{multi['id']}",
            json={"tags": ["dynamics", "multiband"], "description": "Multiband compressor"},
        )
        self.c.put(
            f"/api/plugins/{eq['id']}",
            json={"tags": ["eq"], "description": "Surgical EQ", "favourite": True},
        )
        self.c.put(
            f"/api/plugins/{verb['id']}",
            json={"tags": ["reverb"], "description": "Hall reverb"},
        )
        grain = self.mk_plugin("Pad Lab", "Acme")
        self.c.put(
            f"/api/plugins/{grain['id']}",
            json={
                "kind": "Instrument",
                "tags": ["synth"],
                "description": "Granular pad instrument for evolving textures",
            },
        )
        tr = self.mk_track("Midnight")
        self.c.post("/api/usage", json={"plugin_id": verb["id"], "track_id": tr["id"]})
        self._enable_assistant()

        def ask(question):
            seen = {}

            def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
                if url.endswith("/embeddings"):
                    return {"data": [{"embedding": [1.0, 0.0, 0.0], "index": 0}]}
                if url.endswith("/chat/completions"):
                    seen["user"] = body["messages"][1]["content"]
                    seen["system"] = body["messages"][0]["content"]
                    return {"choices": [{"message": {"content": "From the catalogue (general advice)."}}]}
                raise AssertionError(url)

            with mock.patch("app.services.assistant._request_json", fake_request):
                r = self.c.post("/api/assistant/chat", json={"question": question})
            self.assertEqual(r.status_code, 200, r.data)
            return seen

        multi_seen = ask("Which plugins can do multiband compression?")
        self.assertIn("Pro-MB", multi_seen["user"])
        self.assertIn("matched tags: dynamics, multiband", multi_seen["user"])
        self.assertNotIn("Pro-Q 3", multi_seen["user"].split("Catalogue shortlist", 1)[-1])
        self.assertIn("use only plug-ins in the catalogue context", multi_seen["system"])

        used = ask("Which reverbs have I used on previous projects?")
        self.assertIn("ValhallaRoom", used["user"])
        self.assertIn("used on Midnight", used["user"])

        fav = ask("Which plugins have I marked as favourites?")
        self.assertIn("Pro-Q 3", fav["user"])
        self.assertIn("favourite", fav["user"])

        pads = ask("Which of my instruments support granular synthesis?")
        self.assertIn("Pad Lab", pads["user"])
        self.assertIn("description", pads["user"])
        self.assertNotIn("ValhallaRoom", pads["user"].split("Catalogue shortlist", 1)[-1])

        missing = ask("Which plugins can do convolution sneezing?")
        self.assertIn("none of the owned plug-ins match", missing["user"])

    def test_catalogue_shortlist_prefers_matching_manual(self):
        pad = self.mk_plugin("Pad Lab", "Acme")
        other = self.mk_plugin("Other Verb", "Acme")
        self.c.put(
            f"/api/plugins/{pad['id']}",
            json={"kind": "Instrument", "tags": ["synth", "granular"], "description": "Granular pads"},
        )
        self.c.put(f"/api/plugins/{other['id']}", json={"tags": ["reverb"], "description": "Hall"})
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            for plug, text, emb in (
                (pad, "Granular engine with evolving texture controls.", [0.2, 1.0, 0.0]),
                (other, "Hall reverb decay and predelay.", [1.0, 0.0, 0.0]),
            ):
                cur = db.execute(
                    "INSERT INTO plugin_manuals (plugin_id, filename, original_name, pages, chunk_count, status) "
                    "VALUES (?, 'a.pdf', 'Manual.pdf', 1, 1, 'ready')",
                    (plug["id"],),
                )
                db.execute(
                    "INSERT INTO manual_chunks (manual_id, plugin_id, page, ord, text, embedding) "
                    "VALUES (?, ?, 3, 0, ?, ?)",
                    (cur.lastrowid, plug["id"], text, json.dumps(emb)),
                )
            db.commit()
        self._enable_assistant()
        seen = {}

        def fake_request(method, url, api_key="", body=None, timeout=8.0, api="openai"):
            if url.endswith("/embeddings"):
                return {"data": [{"embedding": [0.2, 1.0, 0.0], "index": 0}]}
            if url.endswith("/chat/completions"):
                seen["user"] = body["messages"][1]["content"]
                return {"choices": [{"message": {"content": "Pad Lab can do this [1]."}}]}
            raise AssertionError(url)

        with mock.patch("app.services.assistant._request_json", fake_request):
            r = self.c.post(
                "/api/assistant/chat",
                json={"question": "Which of my instruments support granular synthesis?"},
            )
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("Granular engine with evolving texture controls.", seen.get("user", ""))
        self.assertIn("Pad Lab", seen.get("user", ""))


class CatalogueMeaning(AppCase):
    def test_concept_phrase_matches_tag_without_the_tag_word(self):
        bass = self.mk_plugin("Low End", "Acme")
        verb = self.mk_plugin("Hall", "Acme")
        self.c.put(f"/api/plugins/{bass['id']}", json={"tags": ["bass"], "description": "Bass tone"})
        self.c.put(f"/api/plugins/{verb['id']}", json={"tags": ["reverb"], "description": "Hall"})
        with self.app.app_context():
            from app.services import catalogue_retrieve

            hits = catalogue_retrieve.shortlist("Give the bottom more weight without mud")
        names = [h["name"] for h in hits]
        self.assertIn("Low End", names)
        self.assertNotIn("Hall", names)

    def test_semantic_match_when_words_differ(self):
        body = self.mk_plugin("Bottom", "Acme")
        other = self.mk_plugin("Click", "Acme")
        self.c.put(
            f"/api/plugins/{body['id']}",
            json={"description": "Adds body to the lowest octave"},
        )
        self.c.put(
            f"/api/plugins/{other['id']}",
            json={"description": "Metronome click sample"},
        )

        def fake_embed(_settings, texts, on_progress=None):
            out = []
            for text in texts:
                low = text.lower()
                if "weight" in low or "lowest octave" in low or "body" in low:
                    out.append([1.0, 0.0])
                else:
                    out.append([0.0, 1.0])
            return out

        with self.app.app_context():
            from app.services import catalogue_retrieve

            with mock.patch("app.services.manuals._embed_texts", fake_embed):
                hits = catalogue_retrieve.shortlist(
                    "Something for more weight",
                    embed={"base_url": "http://127.0.0.1:9", "embedding_model": "test"},
                )
        names = [h["name"] for h in hits]
        self.assertIn("Bottom", names)
        bottom = next(h for h in hits if h["name"] == "Bottom")
        self.assertTrue(any(src in ("meaning", "tags: bass") or "bass" in src for src in bottom["sources"]))

    def test_generic_mix_word_does_not_outrank_glue(self):
        glue = self.mk_plugin("Bus Glue", "Acme")
        named = self.mk_plugin("Mix DRUMS", "Acme")
        self.c.put(f"/api/plugins/{glue['id']}", json={"tags": ["dynamics"], "description": "Bus compressor for glue"})
        self.c.put(f"/api/plugins/{named['id']}", json={"description": "Drum mix helper"})
        with self.app.app_context():
            from app.services import catalogue_retrieve

            hits = catalogue_retrieve.shortlist("Something that glues a mix together")
        names = [h["name"] for h in hits]
        self.assertIn("Bus Glue", names)
        self.assertNotIn("Mix DRUMS", names)

    def test_deess_matches_compact_plugin_name(self):
        deess = self.mk_plugin("Nectar 4 DeEsser", "iZotope")
        vocal = self.mk_plugin("CLA Vocals", "Waves")
        self.c.put(f"/api/plugins/{deess['id']}", json={"tags": ["vocal"], "description": "De-esser"})
        self.c.put(f"/api/plugins/{vocal['id']}", json={"tags": ["vocal"], "description": "Vocal chain"})
        with self.app.app_context():
            from app.services import catalogue_retrieve

            hits = catalogue_retrieve.shortlist("What could I use to de-ess a vocal?")
        names = [h["name"] for h in hits]
        self.assertEqual(names[0], "Nectar 4 DeEsser")
        self.assertIn("CLA Vocals", names)

    def test_deess_matches_esser_plugin_name(self):
        esser = self.mk_plugin("Re-Esser", "Acme")
        vocal = self.mk_plugin("CLA Vocals", "Waves")
        self.c.put(f"/api/plugins/{esser['id']}", json={"description": "Sibilance control"})
        self.c.put(f"/api/plugins/{vocal['id']}", json={"tags": ["vocal"], "description": "Vocal chain"})
        with self.app.app_context():
            from app.services import catalogue_retrieve

            hits = catalogue_retrieve.shortlist("What could I use to de-ess a vocal?")
        names = [h["name"] for h in hits]
        self.assertIn("Re-Esser", names)
        self.assertLess(names.index("Re-Esser"), names.index("CLA Vocals"))


class ChatHistoryClean(unittest.TestCase):
    def test_drops_oldest_when_over_budget(self):
        from app.services import producer_chat as pc

        history = []
        for i in range(30):
            history.append({"role": "user", "text": f"Q{i} " + ("x" * 500)})
            history.append({"role": "assistant", "text": f"A{i} " + ("y" * 500)})
        cleaned = pc.clean_history(history)
        self.assertLessEqual(len(cleaned), pc._MAX_HISTORY_MSGS)
        self.assertLessEqual(sum(len(m["content"]) for m in cleaned), pc._MAX_HISTORY_CHARS)
        self.assertEqual(cleaned[0]["role"], "user")
        self.assertEqual(cleaned[-1]["role"], "assistant")
        self.assertTrue(cleaned[-1]["content"].startswith("A29"))
