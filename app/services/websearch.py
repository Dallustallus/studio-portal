"""Optional web search for Producer chat. Public addresses only (see webfetch)."""
from __future__ import annotations

import re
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
_STOP = frozenset(
    "a an the is are was were be been being too for of to in on at my your this that "
    "what how why when who do does did can could should would with without from into "
    "about just really very it its and or if then than as by".split()
)
_JUNK_HOSTS = (
    "ludwig.guru",
    "dictionary.com",
    "merriam-webster.com",
    "thesaurus.com",
    "dictionary.cambridge.org",
    "oxfordlearnersdictionaries.com",
    "vocabulary.com",
)
_CHALLENGE = re.compile(
    r"client challenge|just a moment|enable javascript|checking your browser|"
    r"attention required|captcha|bots use duckduckgo|please complete the security check",
    re.I,
)
_MIX_QUERY = re.compile(
    r"\b(mix|master|stereo|width|wide|lufs|loud(?:ness)?|bounce|headroom|mono|"
    r"spectral|clip(?:ping)?|phase|correlation)\b",
    re.I,
)
_HOWTO_QUERY = re.compile(r"\b(cubase|how (?:do|to)|shortcut|export)\b", re.I)
_ALIASES = {
    "wide": ("wide", "width", "wider"),
    "width": ("width", "wide", "wider"),
    "mix": ("mix", "mixing", "mixed", "mixes"),
    "master": ("master", "mastering", "masters", "mastered"),
    "loud": ("loud", "loudness"),
    "clip": ("clip", "clipping", "clipped", "clips"),
    "phase": ("phase", "phasing"),
}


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


def bias_query(question: str) -> str:
    """Nudge mix questions toward audio results instead of grammar or shopping pages."""
    q = (question or "").strip()[:200]
    if q and _MIX_QUERY.search(q) and not _HOWTO_QUERY.search(q):
        extra = " stereo mix music production"
        if extra.strip() not in q.lower():
            q = (q + extra)[:200]
    return q


def _content_tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if t not in _STOP and len(t) >= 2]


def _host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def is_challenge(text: str) -> bool:
    return bool(_CHALLENGE.search(text or ""))


def relevant(query: str, hit: dict) -> bool:
    tokens = _content_tokens(query)
    if not tokens:
        return True
    hay = " ".join(
        [
            hit.get("title") or "",
            hit.get("snippet") or "",
            hit.get("excerpt") or "",
            hit.get("url") or "",
        ]
    ).lower()
    matched = sum(1 for t in tokens if any(alias in hay for alias in _ALIASES.get(t, (t,))))
    need = len(tokens) if len(tokens) <= 3 else max(2, (len(tokens) + 1) // 2)
    return matched >= need


def usable_hit(query: str, hit: dict) -> bool:
    host = _host(hit.get("url") or "")
    if any(host == junk or host.endswith("." + junk) for junk in _JUNK_HOSTS):
        return False
    blob = f"{hit.get('title') or ''} {hit.get('snippet') or ''} {hit.get('excerpt') or ''}"
    if is_challenge(blob):
        return False
    return relevant(query, hit)


def search(query: str, limit: int = MAX_RESULTS) -> list[dict]:
    original = (query or "").strip()[:200]
    q = bias_query(original)
    if not q:
        return []
    for base in SEARCH_URLS:
        url = base + "?" + urllib.parse.urlencode({"q": q})
        try:
            _final, _ctype, body = webfetch.fetch(url, 800_000, False, accept="text/html")
        except webfetch.FetchError:
            continue
        hits = [h for h in _parse_results(body.decode("utf-8", errors="replace")) if usable_hit(original, h)]
        if hits:
            return hits[:limit]
    return []


def gather(query: str) -> list[dict]:
    """Search, then pull a short public-page excerpt for each hit. Failures are skipped."""
    original = (query or "").strip()
    hits = []
    try:
        hits = search(original)
    except Exception:
        return []
    out = []
    for hit in hits:
        item = dict(hit)
        snippet = hit.get("snippet") or ""
        try:
            page = webfetch.page_text(hit["url"], PAGE_CHARS)
            page_title = page.get("title") or ""
            page_text = page.get("text") or ""
            if is_challenge(page_title) or is_challenge(page_text[:240]):
                item["excerpt"] = snippet
            else:
                if page_title:
                    item["title"] = page_title
                if page_text:
                    item["excerpt"] = page_text
                item["url"] = page.get("url") or hit["url"]
        except webfetch.FetchError:
            item["excerpt"] = snippet
        if not item.get("excerpt"):
            item["excerpt"] = snippet
        if item.get("excerpt") and usable_hit(original, item):
            out.append(item)
    return out
