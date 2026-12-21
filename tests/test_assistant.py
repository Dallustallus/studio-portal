"""Producer assistant settings + connection test (mocked HTTP)."""
import json
import unittest
from unittest import mock

from tests.helpers import AppCase


class AssistantSanitise(unittest.TestCase):
    def test_empty_key_keeps_previous(self):
        from app.services import assistant as asst

        prev = {**asst.DEFAULTS, "api_key": "secret", "model": "m1"}
        out = asst.sanitise({"model": "m2", "api_key": "••••••••"}, previous=prev)
        self.assertEqual(out["api_key"], "secret")
        self.assertEqual(out["model"], "m2")
        masked = asst.sanitise({"api_key": "********"}, previous=prev)
        self.assertEqual(masked["api_key"], "secret")
        dropped = asst.load_settings({"api_key": "********"})
        self.assertEqual(dropped["api_key"], "")

    def test_blank_key_clears(self):
        from app.services import assistant as asst

        prev = {**asst.DEFAULTS, "api_key": "secret"}
        out = asst.sanitise({"api_key": ""}, previous=prev)
        self.assertEqual(out["api_key"], "")

    def test_public_view_masks_key(self):
        from app.services import assistant as asst

        view = asst.public_view({**asst.DEFAULTS, "api_key": "secret", "enabled": True})
        self.assertTrue(view["has_key"])
        self.assertEqual(view["api_key"], "••••••••")
        self.assertNotIn("secret", json.dumps(view))


class AssistantApi(AppCase):
    def test_get_defaults(self):
        r = self.c.get("/api/assistant")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertFalse(body["enabled"])
        self.assertTrue(body["base_url"].startswith("http"))
        self.assertEqual(body["embedding_model"], "nomic-embed-text")
        self.assertFalse(body["has_key"])
        self.assertEqual(body["api_key"], "")
        self.assertFalse(body["web_search"])
        self.assertTrue(body["providers"])
        self.assertEqual(body["providers"][0]["id"], "local")

    def test_put_and_mask(self):
        r = self.c.put(
            "/api/assistant",
            json={
                "enabled": True,
                "base_url": "http://127.0.0.1:9999/v1/",
                "model": "test-model",
                "embedding_model": "bge-small",
                "api_key": "tok-abc",
                "web_search": True,
            },
        )
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertTrue(body["enabled"])
        self.assertEqual(body["base_url"], "http://127.0.0.1:9999/v1")
        self.assertEqual(body["model"], "test-model")
        self.assertEqual(body["embedding_model"], "bge-small")
        self.assertTrue(body["web_search"])
        self.assertTrue(body["has_key"])
        self.assertEqual(body["api_key"], "••••••••")

        again = self.c.get("/api/assistant").get_json()
        self.assertTrue(again["has_key"])

        # Keep key when UI sends the mask
        kept = self.c.put(
            "/api/assistant",
            json={"enabled": True, "base_url": "http://127.0.0.1:9999/v1", "model": "m2", "api_key": "••••••••"},
        ).get_json()
        self.assertTrue(kept["has_key"])
        self.assertEqual(kept["model"], "m2")
        self.assertTrue(kept["web_search"])

    def test_connection_ok(self):
        payload = {"data": [{"id": "llama-8b"}, {"id": "other"}]}

        def fake_urlopen(req, timeout=8.0):  # noqa: ARG001
            class Resp:
                def read(self):
                    return json.dumps(payload).encode()

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            self.assertIn("/models", req.full_url)
            return Resp()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            r = self.c.post(
                "/api/assistant/test",
                json={"base_url": "http://127.0.0.1:8888/v1", "model": "llama-8b", "api_key": ""},
            )
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertTrue(body["ok"])
        self.assertIn("llama-8b", body["message"])
        self.assertIn("llama-8b", body["models"])

    def test_connection_unreachable(self):
        import urllib.error

        def boom(*a, **k):
            raise urllib.error.URLError("refused")

        with mock.patch("urllib.request.urlopen", boom):
            r = self.c.post(
                "/api/assistant/test",
                json={"base_url": "http://127.0.0.1:1/v1", "model": "", "api_key": ""},
            )
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertFalse(body["ok"])
        self.assertIn("Could not reach", body["message"])

    def test_add_cloud_provider_keeps_local_and_masks_keys(self):
        self.c.put(
            "/api/assistant",
            json={
                "enabled": True,
                "base_url": "http://127.0.0.1:8888/v1",
                "model": "local-chat",
                "embedding_model": "nomic-embed-text",
                "api_key": "local-key",
            },
        )
        r = self.c.put(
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
                        "embedding_model": "nomic-embed-text",
                        "api_key": "••••••••",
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
                "active_chat_id": "openai",
            },
        )
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertEqual(len(body["providers"]), 2)
        self.assertEqual(body["active_chat_id"], "openai")
        self.assertEqual(body["embedding_provider_id"], "local")
        self.assertEqual(body["model"], "gpt-4o-mini")
        self.assertEqual(body["base_url"], "http://127.0.0.1:8888/v1")
        cloud = next(p for p in body["providers"] if p["id"] == "openai")
        self.assertTrue(cloud["has_key"])
        self.assertEqual(cloud["api_key"], "••••••••")
        self.assertNotIn("sk-cloud", json.dumps(body))
        self.assertNotIn("local-key", json.dumps(body))

        switched = self.c.put("/api/assistant", json={"active_chat_id": "local"}).get_json()
        self.assertEqual(switched["active_chat_id"], "local")
        self.assertEqual(len(switched["providers"]), 2)
        self.assertTrue(next(p for p in switched["providers"] if p["id"] == "openai")["has_key"])

    def test_presets_include_anthropic(self):
        body = self.c.get("/api/assistant").get_json()
        ids = [p["id"] for p in body["presets"]]
        self.assertIn("anthropic", ids)
        anth = next(p for p in body["presets"] if p["id"] == "anthropic")
        self.assertEqual(anth["api"], "anthropic")
        self.assertTrue(anth["base_url"].startswith("https://api.anthropic.com/"))

    def test_cloud_connection_uses_selected_provider(self):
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
                        "embedding_model": "nomic-embed-text",
                        "api_key": "local-key",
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

        def fake_urlopen(req, timeout=8.0):  # noqa: ARG001
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")

            class Resp:
                def read(self):
                    return json.dumps({"data": [{"id": "gpt-4o-mini"}]}).encode()

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            return Resp()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            r = self.c.post("/api/assistant/test", json={"provider_id": "openai"})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.get_json()["ok"])
        self.assertIn("api.openai.com", seen.get("url", ""))
        self.assertEqual(seen.get("auth"), "Bearer sk-cloud")

    def test_anthropic_connection_uses_native_headers(self):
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
                        "embedding_model": "nomic-embed-text",
                        "api_key": "local-key",
                    },
                    {
                        "id": "anthropic",
                        "name": "Anthropic",
                        "kind": "cloud",
                        "api": "anthropic",
                        "base_url": "https://api.anthropic.com/v1",
                        "model": "claude-sonnet-4-5",
                        "api_key": "sk-ant-test",
                    },
                ],
                "embedding_provider_id": "local",
                "active_chat_id": "anthropic",
            },
        )
        seen = {}

        def fake_urlopen(req, timeout=8.0):  # noqa: ARG001
            seen["url"] = req.full_url
            seen["key"] = req.get_header("X-api-key")
            seen["version"] = req.get_header("Anthropic-version")
            seen["auth"] = req.get_header("Authorization")

            class Resp:
                def read(self):
                    return json.dumps({"data": [{"id": "claude-sonnet-4-5"}]}).encode()

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            return Resp()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            r = self.c.post("/api/assistant/test", json={"provider_id": "anthropic"})
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertTrue(body["ok"], body)
        self.assertIn("api.anthropic.com/v1/models", seen.get("url", ""))
        self.assertIn("limit=100", seen.get("url", ""))
        self.assertEqual(seen.get("key"), "sk-ant-test")
        self.assertEqual(seen.get("version"), "2023-06-01")
        self.assertIsNone(seen.get("auth"))
        self.assertNotIn("sk-ant-test", json.dumps(body))

    def test_list_and_select_chat_model(self):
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
                        "embedding_model": "nomic-embed-text",
                        "api_key": "local-key",
                    },
                    {
                        "id": "anthropic",
                        "name": "Anthropic",
                        "kind": "cloud",
                        "api": "anthropic",
                        "base_url": "https://api.anthropic.com/v1",
                        "model": "claude-haiku-5-5",
                        "api_key": "sk-ant",
                    },
                ],
                "embedding_provider_id": "local",
                "active_chat_id": "local",
            },
        )

        def fake_urlopen(req, timeout=0):
            payload = {
                "data": [
                    {"id": "claude-haiku-5-5"},
                    {"id": "claude-sonnet-4-5"},
                    {"id": "nomic-embed-text"},
                ]
            }

            class Resp:
                def read(self):
                    return json.dumps(payload).encode()

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            self.assertIn("/models", req.full_url)
            return Resp()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            r = self.c.get("/api/assistant/providers/anthropic/models")
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertTrue(body["ok"])
        self.assertIn("claude-sonnet-4-5", body["models"])
        self.assertNotIn("nomic-embed-text", body["models"])
        self.assertNotIn("sk-ant", json.dumps(body))

        missing = self.c.get("/api/assistant/providers/nope/models")
        self.assertEqual(missing.status_code, 404)

        picked = self.c.post(
            "/api/assistant/select",
            json={"provider_id": "anthropic", "model": "claude-sonnet-4-5"},
        )
        self.assertEqual(picked.status_code, 200, picked.data)
        view = picked.get_json()
        self.assertEqual(view["active_chat_id"], "anthropic")
        self.assertEqual(view["model"], "claude-sonnet-4-5")
        cloud = next(p for p in view["providers"] if p["id"] == "anthropic")
        self.assertEqual(cloud["model"], "claude-sonnet-4-5")
        self.assertTrue(cloud["has_key"])
        self.assertNotIn("sk-ant", json.dumps(view))


class AnthropicChat(unittest.TestCase):
    def test_headers_and_text(self):
        from app.services import assistant as asst

        headers = asst.request_headers("sk-ant", "anthropic")
        self.assertEqual(headers["x-api-key"], "sk-ant")
        self.assertEqual(headers["anthropic-version"], asst.ANTHROPIC_VERSION)
        self.assertNotIn("Authorization", headers)
        self.assertEqual(
            asst.anthropic_text({"content": [{"type": "text", "text": "Hi"}, {"type": "thinking", "thinking": "x"}]}),
            "Hi",
        )
        self.assertEqual(asst.api_style({"base_url": "https://api.anthropic.com/v1"}), "anthropic")

    def test_stream_yields_text_delta(self):
        from app.services import manuals as man

        lines = [
            b"event: content_block_delta\n",
            b'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"hmm"}}\n',
            b"event: content_block_delta\n",
            b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hello"}}\n',
            b"event: message_stop\n",
            b'data: {"type":"message_stop"}\n',
        ]

        class Resp:
            def __iter__(self):
                return iter(lines)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        seen = {}

        def fake_urlopen(req, timeout=180.0):  # noqa: ARG001
            seen["url"] = req.full_url
            seen["key"] = req.get_header("X-api-key")
            seen["body"] = json.loads(req.data.decode())
            return Resp()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            out = list(
                man._chat_stream(
                    {
                        "base_url": "https://api.anthropic.com/v1",
                        "api": "anthropic",
                        "model": "claude-sonnet-4-5",
                        "api_key": "sk-ant",
                    },
                    "sys",
                    "hi",
                )
            )
        self.assertEqual(out, ["Hello"])
        self.assertTrue(seen["url"].endswith("/messages"))
        self.assertEqual(seen["key"], "sk-ant")
        self.assertTrue(seen["body"]["stream"])
        self.assertEqual(seen["body"]["system"], "sys")
        self.assertNotIn("temperature", seen["body"])
        self.assertEqual(seen["body"]["messages"], [{"role": "user", "content": "hi"}])
