"""Listen-address preference (launcher.json bind) and Settings API."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import AppCase


class BindResolve(unittest.TestCase):
    def test_default_is_localhost(self):
        from app import launcher

        with tempfile.TemporaryDirectory() as tmp:
            appdata = Path(tmp) / "AppData"
            with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}, clear=False):
                os.environ.pop("HOST", None)
                os.environ.pop("STUDIO_BOUND", None)
                host, src = launcher.resolve_bind()
                self.assertEqual(host, "127.0.0.1")
                self.assertEqual(src, "default")

    def test_preferred_lan_and_host_env_wins(self):
        from app import launcher

        with tempfile.TemporaryDirectory() as tmp:
            appdata = Path(tmp) / "AppData"
            with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}, clear=False):
                os.environ.pop("HOST", None)
                launcher.write_preferred_bind("0.0.0.0")
                host, src = launcher.resolve_bind()
                self.assertEqual((host, src), ("0.0.0.0", "preferred"))
                with mock.patch.dict(os.environ, {"HOST": "127.0.0.1"}):
                    host, src = launcher.resolve_bind()
                    self.assertEqual((host, src), ("127.0.0.1", "env"))
                launcher.write_preferred_bind("127.0.0.1")

    def test_missing_lan_ip_falls_back(self):
        from app import launcher

        with tempfile.TemporaryDirectory() as tmp:
            appdata = Path(tmp) / "AppData"
            with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}, clear=False):
                os.environ.pop("HOST", None)
                launcher.write_preferred_bind("192.168.254.254")
                with mock.patch.object(launcher, "local_ipv4_addresses", return_value=["192.168.0.20"]):
                    host, src = launcher.resolve_bind()
                self.assertEqual(host, "127.0.0.1")
                self.assertEqual(src, "default")
                launcher.write_preferred_bind(None)

    def test_connect_host_maps_all_interfaces(self):
        from app import launcher

        self.assertEqual(launcher.connect_host("0.0.0.0"), "127.0.0.1")
        self.assertEqual(launcher.connect_host("192.168.0.20"), "192.168.0.20")

    def test_write_bind_keeps_instance_key(self):
        from app import launcher

        with tempfile.TemporaryDirectory() as tmp:
            appdata = Path(tmp) / "AppData"
            with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}, clear=False):
                launcher.write_preferred_instance(str(Path(tmp) / "data"))
                launcher.write_preferred_bind("0.0.0.0")
                cfg = json.loads(launcher.launcher_config_path().read_text(encoding="utf-8"))
                self.assertIn("instance", cfg)
                self.assertEqual(cfg["bind"], "0.0.0.0")
                launcher.write_preferred_bind("127.0.0.1")
                cfg = json.loads(launcher.launcher_config_path().read_text(encoding="utf-8"))
                self.assertIn("instance", cfg)
                self.assertNotIn("bind", cfg)


class BindApi(AppCase):
    def test_get_and_put(self):
        with tempfile.TemporaryDirectory() as tmp:
            appdata = Path(tmp) / "AppData"
            with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}):
                os.environ.pop("HOST", None)
                os.environ.pop("STUDIO_BOUND", None)
                # The live launcher preference must not decide what this isolated app is bound to.
                self.app.config["BOUND_HOST"] = "127.0.0.1"
                r = self.c.get("/api/bind")
                self.assertEqual(r.status_code, 200)
                body = r.get_json()
                self.assertEqual(body["preferred"], "127.0.0.1")
                self.assertTrue(any(c["value"] == "127.0.0.1" for c in body["choices"]))
                self.assertTrue(any(c["value"] == "0.0.0.0" for c in body["choices"]))

                bad = self.c.put("/api/bind", json={"bind": "8.8.8.8"})
                self.assertEqual(bad.status_code, 400)

                put = self.c.put("/api/bind", json={"bind": "0.0.0.0"})
                self.assertEqual(put.status_code, 200, put.data)
                self.assertEqual(put.get_json()["preferred"], "0.0.0.0")
                self.assertEqual(put.get_json()["pending"], "0.0.0.0")

                local = self.c.put("/api/bind", json={"bind": "127.0.0.1"})
                self.assertEqual(local.status_code, 200)
                self.assertEqual(local.get_json()["preferred"], "127.0.0.1")
