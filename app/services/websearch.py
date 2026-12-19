"""Optional web search for Producer chat. Public addresses only (see webfetch)."""
from __future__ import annotations

import urllib.parse
from html.parser import HTMLParser

from . import webfetch

# html.duckduckgo.com often answers bots with a challenge page; lite still returns results.
SEARCH_URLS = (
    "https://lite.duckduckgo.com/lite/",
    "https://html.duckduckgo.com/html/",
)
MAX_RESULTS = 4
SNIPPET_CHARS = 280
PAGE_CHARS = 1400


class _DdgParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self._href = ""
        self._title: list[str] = []
        self._in_title = False
        self._in_snip = False
        self._snip: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        cls = a.get("class", "")
        if tag == "a" and ("result__a" in cls or "result-link" in cls):
            self._flush()
            self._href = a.get("href") or ""
            self._title = []
            self._in_title = True
        elif "result__snippet" in cls or "result-snippet" in cls:
            self._in_snip = True
            self._snip = []

    def handle_endtag(self, tag):
        if tag == "a" and self._in_title:
            self._in_title = False
        if self._in_snip and tag in ("a", "td", "div"):
            self._in_snip = False
            self._flush()

    def handle_data(self, data):
        if self._in_title:
            self._title.append(data)
        elif self._in_snip:
            self._snip.append(data)

    def close(self):
        self._flush()
        super().close()

    def _flush(self):
        title = " ".join(self._title).strip()
        url = _unwrap(self._href)
        if title and url and not any(r["url"] == url for r in self.results):
            self.results.append(
                {
                    "title": title[:160],
                    "url": url,
                    "snippet": " ".join(self._snip).strip()[:SNIPPET_CHARS],
                }
            )
        self._href = ""
        self._title = []
        self._snip = []


def _unwrap(href: str) -> str:
    href = (href or "").strip()
    if href.startswith("//"):
        href = "https:" + href
    parts = urllib.parse.urlsplit(href)
    qs = urllib.parse.parse_qs(parts.query)
    if "uddg" in qs and qs["uddg"]:
        href = qs["uddg"][0]
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return ""


def _parse_results(html: str) -> list[dict]:
    if "anomaly-modal" in html or "bots use DuckDuckGo" in html:
        return []
    parser = _DdgParser()
    parser.feed(html)
    parser.close()
    return parser.results


def search(query: str, limit: int = MAX_RESULTS) -> list[dict]:
    q = (query or "").strip()[:200]
    if not q:
        return []
    for base in SEARCH_URLS:
        url = base + "?" + urllib.parse.urlencode({"q": q})
        try:
            _final, _ctype, body = webfetch.fetch(url, 800_000, False, accept="text/html")
        except webfetch.FetchError:
            continue
        hits = _parse_results(body.decode("utf-8", errors="replace"))
        if hits:
            return hits[:limit]
    return []


def gather(query: str) -> list[dict]:
    """Search, then pull a short public-page excerpt for each hit. Failures are skipped."""
    hits = []
    try:
        hits = search(query)
    except Exception:
        return []
    out = []
    for hit in hits:
        item = dict(hit)
        try:
            page = webfetch.page_text(hit["url"], PAGE_CHARS)
            if page.get("title"):
                item["title"] = page["title"]
            if page.get("text"):
                item["excerpt"] = page["text"]
            item["url"] = page.get("url") or hit["url"]
        except webfetch.FetchError:
            item["excerpt"] = hit.get("snippet") or ""
        if item.get("excerpt") or item.get("snippet"):
            if not item.get("excerpt"):
                item["excerpt"] = item.get("snippet") or ""
            out.append(item)
    return out
