"""Windows DPAPI protect/unprotect for assistant API keys and licence serials."""
import json
import sys
import unittest

from tests.helpers import AppCase


class SecretsUnit(unittest.TestCase):
    def test_empty(self):
        from app.services import secrets

        self.assertEqual(secrets.protect(""), "")
        self.assertEqual(secrets.unprotect(""), "")

    def test_legacy_plaintext_readable(self):
        from app.services import secrets

        self.assertEqual(secrets.unprotect("plain-serial"), "plain-serial")

    def test_round_trip(self):
        from app.services import secrets

        out = secrets.protect("tok-secret-xyz")
        if sys.platform == "win32":
            self.assertTrue(secrets.is_protected(out))
            self.assertNotIn("tok-secret-xyz", out)
        else:
            self.assertEqual(out, "tok-secret-xyz")
        self.assertEqual(secrets.unprotect(out), "tok-secret-xyz")

    def test_protect_idempotent(self):
        from app.services import secrets

        once = secrets.protect("abc")
        twice = secrets.protect(once)
        self.assertEqual(once, twice)
        self.assertEqual(secrets.unprotect(twice), "abc")


class AssistantEncrypted(AppCase):
    def test_put_stores_prefix_get_masks(self):
        from app.services import secrets

        r = self.c.put(
            "/api/assistant",
            json={
                "enabled": True,
                "base_url": "http://127.0.0.1:8888/v1",
                "model": "m",
                "embedding_model": "nomic-embed-text",
                "api_key": "live-key-99",
            },
        )
        self.assertEqual(r.status_code, 200, r.data)
        body = r.get_json()
        self.assertTrue(body["has_key"])
        self.assertEqual(body["api_key"], "••••••••")
        self.assertNotIn("live-key-99", json.dumps(body))

        row = self.app.app_context()
        with row:
            from app.db import get_setting

            stored = get_setting("assistant")
            key = (stored or {}).get("api_key") or ""
            if sys.platform == "win32":
                self.assertTrue(secrets.is_protected(key))
                self.assertNotIn("live-key-99", key)
            self.assertEqual(secrets.unprotect(key), "live-key-99")


class SerialEncrypted(AppCase):
    def test_write_encrypts_get_decrypts(self):
        from app.services import secrets

        p = self.mk_plugin()
        put = self.c.put(f"/api/plugins/{p['id']}", json={"licence_serial": "SERIAL-ABC"})
        self.assertEqual(put.status_code, 200, put.data)

        with self.app.app_context():
            from app.db import one

            row = one("SELECT licence_serial FROM plugins WHERE id = ?", (p["id"],))
            stored = row["licence_serial"]
            if sys.platform == "win32":
                self.assertTrue(secrets.is_protected(stored))
                self.assertNotIn("SERIAL-ABC", stored)

        got = self.c.get(f"/api/plugins/{p['id']}/serial")
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.get_json()["serial"], "SERIAL-ABC")

    def test_migrate_plaintext(self):
        from app.services import secrets

        p = self.mk_plugin()
        with self.app.app_context():
            from app.db import get_db

            db = get_db()
            db.execute(
                "UPDATE plugins SET licence_serial = ? WHERE id = ?",
                ("LEGACY-PLAIN", p["id"]),
            )
            db.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (
                    "assistant",
                    json.dumps(
                        {
                            "enabled": False,
                            "base_url": "http://127.0.0.1:8888/v1",
                            "model": "",
                            "embedding_model": "nomic-embed-text",
                            "api_key": "legacy-api",
                        }
                    ),
                ),
            )
            n = secrets.migrate_db(db)
            db.commit()
            self.assertGreaterEqual(n, 1)
            serial = db.execute(
                "SELECT licence_serial FROM plugins WHERE id = ?", (p["id"],)
            ).fetchone()[0]
            asst = json.loads(
                db.execute("SELECT value FROM app_settings WHERE key='assistant'").fetchone()[0]
            )
            if sys.platform == "win32":
                self.assertTrue(secrets.is_protected(serial))
                self.assertTrue(secrets.is_protected(asst["api_key"]))
            self.assertEqual(secrets.unprotect(serial), "LEGACY-PLAIN")
            self.assertEqual(secrets.unprotect(asst["api_key"]), "legacy-api")
            # second pass is a no-op
            self.assertEqual(secrets.migrate_db(db), 0)
