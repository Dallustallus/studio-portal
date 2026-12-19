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
