"""Refuse machine-local path APIs when the request did not come from this PC."""
from __future__ import annotations

from flask import abort, request

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def require_loopback() -> None:
    addr = (request.remote_addr or "").split("%")[0].strip().lower()
    if addr not in _LOOPBACK:
        abort(403)
