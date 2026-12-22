"""Fetch a vendor web page (or image) on behalf of the user, safely.

The server only talks to public web addresses: anything that resolves to a private, loopback or
link-local address is refused (so the feature can't be used to poke around your network), every
redirect is re-checked, and downloads are size-limited.
"""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import urllib.parse
from html.parser import HTMLParser

UA = "Mozilla/5.0 (compatible; StudioPortal/1.0; personal plug-in catalogue)"
TIMEOUT = 8


class FetchError(Exception):
    """Message is safe to show to the user."""


def _resolve(url: str, allow_private: bool) -> tuple[urllib.parse.SplitResult, str, int]:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise FetchError("Only http and https addresses can be fetched.")
    host = parts.hostname
    if not host:
        raise FetchError("That doesn't look like a web address.")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise FetchError(f"Couldn't find {host}.")
    chosen = ""
    for info in infos:
        candidate = info[4][0]
        ip = ipaddress.ip_address(candidate)
        if not allow_private and not ip.is_global:
            raise FetchError("That address points inside your own network, so it was not fetched.")
        if not chosen:
            chosen = candidate
    if not chosen:
        raise FetchError(f"Couldn't find {host}.")
    return parts, chosen, port


def _host_header(parts: urllib.parse.SplitResult, port: int) -> str:
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    default = 443 if parts.scheme == "https" else 80
    if port != default:
        return f"{host}:{port}"
    return host


def _request_pinned(
    parts: urllib.parse.SplitResult, ip: str, port: int, accept: str, max_bytes: int
) -> tuple[int, str, bytes, str]:
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    headers = {
        "Host": _host_header(parts, port),
        "User-Agent": UA,
        "Accept": accept,
        "Connection": "close",
    }
    conn: http.client.HTTPConnection
    if parts.scheme == "https":
        conn = http.client.HTTPSConnection(parts.hostname, port, timeout=TIMEOUT, context=ssl.create_default_context())
    else:
        conn = http.client.HTTPConnection(parts.hostname, port, timeout=TIMEOUT)
    sock = None
    try:
        sock = socket.create_connection((ip, port), TIMEOUT)
        if parts.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=parts.hostname)
        conn.sock = sock
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        body = resp.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise FetchError("That file is too large to fetch.")
        ctype = (resp.getheader("Content-Type") or "").split(";")[0].strip().lower()
        location = resp.getheader("Location") or ""
        return resp.status, ctype, body, location
    finally:
        conn.close()
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def fetch(url: str, max_bytes: int, allow_private: bool = False, accept: str = "*/*") -> tuple[str, str, bytes]:
    """Return (final_url, content_type, body). Raises FetchError."""
    url = (url or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    current = url
    try:
        for _ in range(6):
            parts, ip, port = _resolve(current, allow_private)
            status, ctype, body, location = _request_pinned(parts, ip, port, accept, max_bytes)
            if status in (301, 302, 303, 307, 308) and location:
                current = urllib.parse.urljoin(current, location)
                continue
            if status >= 400:
                raise FetchError(f"The site answered with an error ({status}).")
            return current, ctype, body
        raise FetchError("That address redirected too many times.")
    except FetchError:
        raise
    except (TimeoutError, socket.timeout):
        raise FetchError("The site took too long to answer.")
    except OSError as e:
        raise FetchError(f"Couldn't reach the site ({e}).")
    except Exception:
        raise FetchError("Couldn't fetch that address.")


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title = ""
        self._in_title = False
        self.icons: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"]
        elif tag == "link" and "icon" in a.get("rel", "").lower() and a.get("href"):
            self.icons.append(a["href"])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title and len(self.title) < 300:
            self.title += data


def _clean(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:limit]


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data and data.strip():
            self.parts.append(data)


def page_text(url: str, limit: int = 1800, allow_private: bool = False) -> dict:
    """Visible text excerpt from a public web page."""
    final, ctype, body = fetch(url, 1_500_000, allow_private, accept="text/html,application/xhtml+xml")
    if "html" not in ctype and ctype:
        raise FetchError("That address isn't a web page.")
    html = body.decode("utf-8", errors="replace")
    meta = _Meta()
    meta.feed(html)
    vis = _VisibleText()
    vis.feed(html)
    text = _clean(" ".join(vis.parts), limit)
    return {
        "url": final,
        "title": _clean(meta.meta.get("og:title") or meta.title, 160),
        "text": text,
    }


def page_info(url: str, allow_private: bool = False) -> dict:
    """Title / description / preview image of a web page."""
    final, ctype, body = fetch(url, 1_500_000, allow_private, accept="text/html,application/xhtml+xml")
    if "html" not in ctype and ctype:
        raise FetchError("That address isn't a web page.")
    parser = _Meta()
    parser.feed(body.decode("utf-8", errors="replace"))
    m = parser.meta
    image = m.get("og:image") or m.get("twitter:image") or ""
    return {
        "url": final,
        "title": _clean(m.get("og:title") or parser.title, 160),
        "description": _clean(m.get("og:description") or m.get("description") or m.get("twitter:description") or "", 700),
        "image": urllib.parse.urljoin(final, image) if image else "",
    }


IMAGE_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}


def fetch_image(url: str, allow_private: bool = False) -> tuple[bytes, str]:
    """Download an image. Returns (bytes, file extension)."""
    _, ctype, body = fetch(url, 8_000_000, allow_private, accept="image/*")
    ext = IMAGE_TYPES.get(ctype)
    if not ext:
        raise FetchError("That address isn't a png, jpg, webp or gif image.")
    return body, ext
