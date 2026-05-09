"""Stateless HMAC-signed tokens for confirm/unsubscribe links.

Format: base64url(payload_json) "." base64url(hmac_sha256(payload_json))
Payload: {"e": email, "p": purpose, "exp": unix_ts}
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

PURPOSE_CONFIRM = "confirm"
PURPOSE_UNSUBSCRIBE = "unsubscribe"
PURPOSE_MANAGE = "manage"

DEFAULT_TTL_SECONDS = 30 * 24 * 3600  # 30 days


class TokenError(Exception):
    pass


def make_token(email: str, purpose: str, secret: str, ttl: int = DEFAULT_TTL_SECONDS) -> str:
    payload = {"e": email.lower(), "p": purpose, "exp": int(time.time()) + ttl}
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha256).digest()
    return f"{_b64(raw)}.{_b64(sig)}"


def verify_token(token: str, expected_purpose: str, secret: str) -> str:
    """Returns the email if valid; raises TokenError otherwise."""
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        raw = _unb64(payload_b64)
        provided_sig = _unb64(sig_b64)
    except Exception as e:
        raise TokenError(f"malformed token: {e}") from e

    expected_sig = hmac.new(secret.encode(), raw, hashlib.sha256).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise TokenError("bad signature")

    try:
        payload = json.loads(raw)
    except Exception as e:
        raise TokenError("bad payload") from e

    if payload.get("p") != expected_purpose:
        raise TokenError("wrong purpose")
    if int(payload.get("exp", 0)) < int(time.time()):
        raise TokenError("expired")
    email = payload.get("e")
    if not email:
        raise TokenError("missing email")
    return email


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)
