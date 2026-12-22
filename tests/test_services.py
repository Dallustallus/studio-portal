import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.helpers import REPORT, AppCase


class CubaseTests(AppCase):
    SAMPLE = REPORT.read_text(encoding="utf-8", errors="replace") if REPORT.exists() else ""

    @unittest.skipUnless(REPORT.exists(), "sample report not present")
    def test_parse_import_diff_and_missing(self):
        from app.services.cubase import import_report as _ir, parse_report
        def import_report(*a, **k):
            with self.app.app_context():
                return _ir(*a, **k)
        self.assertGreater(len(parse_report(self.SAMPLE)), 500)
        pre = import_report(self.SAMPLE, apply=False)
        self.assertEqual(self.c.get("/api/plugins").get_json(), [], "preview writes nothing")
        first = import_report(self.SAMPLE, apply=True, filename="r.txt")
        self.assertEqual(len(first["new"]), pre["found"])
        again = import_report(self.SAMPLE, apply=True)
        self.assertEqual((len(again["new"]), len(again["changed"]), len(again["missing"])), (0, 0, 0))
        # drop one plug-in from the report: it must be flagged missing, not deleted
        victim = first["new"][0]
        lines = [l for l in self.SAMPLE.splitlines() if victim["name"] not in l]
        res = import_report("\n".join(lines), apply=True)
        self.assertTrue(any(m["name"] == victim["name"] for m in res["missing"]))
        names = [p["name"] for p in self.c.get("/api/plugins").get_json()]
        self.assertIn(victim["name"], names)
        back = import_report(self.SAMPLE, apply=True)
        self.assertTrue(any(r["name"] == victim["name"] for r in back["restored"]))
        log = self.c.get("/api/import-log").get_json()
        self.assertGreaterEqual(len(log), 3)

    def test_report_encodings(self):
        from app.services.cubase import decode_report
        s = "VST3 Plug-ins £ café"
        for raw in (s.encode("utf-8"), b"\xef\xbb\xbf" + s.encode("utf-8"), s.encode("utf-16"),
                    s.encode("utf-16-le"), s.encode("cp1252")):
            self.assertEqual(decode_report(raw).lstrip("\ufeff"), s, raw[:6])

    def test_schema_default_currency_is_pound(self):
        r = self.mk_plugin()
        from app.db import get_db
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT licence_currency FROM plugins").fetchone()[0], "£")

    def test_blocklist(self):
        from app.services.cubase import parse_blocklist
        txt = ("Plug-ins that have been added to the blocklist\n=====\n"
               "C:\\Program Files\\Common Files\\VST3\\Bad Synth.vst3 (Crashed)\n=====\n")
        self.assertEqual(parse_blocklist(txt)[0]["name"], "Bad Synth")


class MatchingTests(unittest.TestCase):
    def test_matching(self):
        from app.services import matching
        prep = matching.prepare([
            {"id": 1, "name": "Pro-Q 3", "vendor": "FabFilter"},
            {"id": 2, "name": "Pro-Q 3 Mono", "vendor": "FabFilter"},
            {"id": 3, "name": "Valhalla VintageVerb", "vendor": "Valhalla DSP"},
        ])
        r = matching.match_files(["Screenshot 2026-01-02 Valhalla VintageVerb.png", "fabfilter_pro-q_3.jpg", "zzzz.png"], prep)
        self.assertEqual(r[0]["candidates"][0]["id"], 3)
        self.assertEqual(r[1]["candidates"][0]["id"], 1)
        self.assertEqual(r[2]["candidates"], [])


class _Page(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (b"<html><head><title>X</title><meta property='og:title' content='Cool Plugin'>"
                b"<meta property='og:description' content='Does things'></head></html>")
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body)

    def log_message(self, *a):
        pass


class WebFetchTests(unittest.TestCase):
    def test_private_addresses_refused(self):
        from app.services import webfetch
        for url in ("http://127.0.0.1/", "http://localhost:5055/", "http://192.168.0.1/", "http://169.254.169.254/latest",
                    "http://[::1]/", "file:///etc/passwd", "ftp://example.com/x", "http:///nohost"):
            with self.assertRaises(webfetch.FetchError, msg=url):
                webfetch.page_info(url)
            with self.assertRaises(webfetch.FetchError, msg=url):
                webfetch.page_text(url)

    def test_parses_open_graph(self):
        from app.services import webfetch
        srv = HTTPServer(("127.0.0.1", 0), _Page)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            info = webfetch.page_info(f"http://127.0.0.1:{srv.server_port}/", allow_private=True)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(info.get("title"), "Cool Plugin")

    def test_fetch_connects_to_resolved_address(self):
        from unittest import mock
        from app.services import webfetch

        seen = {}

        def fake_connect(address, timeout):
            seen["address"] = address
            raise OSError("stop")

        with mock.patch("app.services.webfetch.socket.getaddrinfo", return_value=[
            (0, 0, 0, "", ("93.184.216.34", 80)),
        ]):
            with mock.patch("app.services.webfetch.socket.create_connection", side_effect=fake_connect):
                with self.assertRaises(webfetch.FetchError):
                    webfetch.fetch("http://example.com/", 1000)
        self.assertEqual(seen.get("address"), ("93.184.216.34", 80))


if __name__ == "__main__":
    unittest.main()
