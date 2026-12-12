"""Signed session tokens.

Tokens carry their own session data plus an HMAC signature, so any process holding
SIREN_SECRET can verify them. This matters on serverless hosts, where the request after a
login may land on a different instance. Without SIREN_SECRET a random per-process key is
used: a restart then invalidates every session.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time

TTL_SECONDS = {"access": 7 * 24 * 3600, "refresh": 30 * 24 * 3600}
_FIELDS = ("id", "username", "role", "member_id")

_KEY = os.environ.get("SIREN_SECRET", "").encode() or secrets.token_bytes(32)
if os.environ.get("VERCEL") and not os.environ.get("SIREN_SECRET"):
    logging.getLogger(__name__).warning(
        "SIREN_SECRET is not set: sessions break whenever a request reaches another instance")


def _sign(body: str) -> str:
    return hmac.new(_KEY, body.encode(), hashlib.sha256).hexdigest()


def issue(account: dict, kind: str) -> str:
    data = {field: account.get(field) for field in _FIELDS}
    data.update(kind=kind, exp=int(time.time()) + TTL_SECONDS[kind], nonce=secrets.token_hex(4))
    body = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
    return f"{body}.{_sign(body)}"


def read(token: str, kind: str) -> dict | None:
    """Session data for a valid, unexpired token of this kind, else None."""
    body, _, signature = token.partition(".")
    if not signature or not hmac.compare_digest(signature.encode(), _sign(body).encode()):
        return None
    data = json.loads(base64.urlsafe_b64decode(body))
    if data["kind"] != kind or data["exp"] < time.time():
        return None
    return {field: data[field] for field in _FIELDS}
