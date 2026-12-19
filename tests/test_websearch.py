"""DuckDuckGo HTML parser + gather (no live network)."""
import unittest
from unittest import mock

from app.services import websearch, webfetch


class DdgParser(unittest.TestCase):
    def test_unwraps_redirect_and_reads_snippet(self):
        html = """
        <a rel="nofollow" class="result__a"
           href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fhelp">Example Help</a>
        <a class="result__snippet" href="https://example.com/help">Short snippet about mixing.</a>
        """
        parser = websearch._DdgParser()
        parser.feed(html)
        parser.close()
        self.assertEqual(len(parser.results), 1)
        self.assertEqual(parser.results[0]["url"], "https://example.com/help")
        self.assertEqual(parser.results[0]["title"], "Example Help")
        self.assertIn("mixing", parser.results[0]["snippet"])

    def test_lite_markup(self):
        html = """
        <a rel="nofollow" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fsupport.spotify.com%2Floudness"
           class='result-link'>Loudness normalization on Spotify</a>
        <td class='result-snippet'>Spotify uses loudness normalization.</td>
        """
        hits = websearch._parse_results(html)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["url"], "https://support.spotify.com/loudness")
        self.assertIn("normalization", hits[0]["snippet"])

    def test_challenge_page_is_empty(self):
        html = "<div class='anomaly-modal'>Unfortunately, bots use DuckDuckGo too.</div>"
        self.assertEqual(websearch._parse_results(html), [])

    def test_unwrap_rejects_non_http(self):
        self.assertEqual(websearch._unwrap("javascript:alert(1)"), "")
        self.assertEqual(websearch._unwrap("/local"), "")


class Gather(unittest.TestCase):
    def test_search_failure_returns_empty(self):
        with mock.patch("app.services.websearch.search", side_effect=webfetch.FetchError("down")):
            self.assertEqual(websearch.gather("lufs"), [])

    def test_page_fetch_failure_keeps_snippet(self):
        hits = [{"title": "A", "url": "https://example.com/a", "snippet": "from search"}]
        with mock.patch("app.services.websearch.search", return_value=hits):
            with mock.patch("app.services.webfetch.page_text", side_effect=webfetch.FetchError("no")):
                out = websearch.gather("q")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["excerpt"], "from search")
        self.assertEqual(out[0]["url"], "https://example.com/a")
