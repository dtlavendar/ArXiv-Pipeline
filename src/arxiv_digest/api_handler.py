"""Lambda entry point for the management HTTP API.

Routes:
  POST /subscribe       body: {email, topics?, keywords?, num_papers?, send_hour_utc?, half_life_days?}
  GET  /confirm?token=  → activates the account
  GET  /unsubscribe?token=  → deletes the account
  POST /preferences     body: {token, ...same prefs as subscribe}

Tokens are HMAC-signed; no session state needed.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from .config import DEFAULT_NUM_PAPERS, DEFAULT_SEND_HOUR_UTC, DEFAULT_WEIGHTS, Settings
from .email_sender import send_confirmation
from .storage import Store, User
from .tokens import (
    PURPOSE_CONFIRM,
    PURPOSE_MANAGE,
    PURPOSE_UNSUBSCRIBE,
    TokenError,
    make_token,
    verify_token,
)

log = logging.getLogger()
log.setLevel(logging.INFO)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALLOWED_TOPICS = {"ai", "nlp", "llm"}


def lambda_handler(event, _context):
    settings = Settings.from_env()
    store = Store(settings.users_table, settings.sent_table, settings.aws_region)

    # Works for both API Gateway HTTP API v2 and a plain dict during local tests.
    method = (
        event.get("requestContext", {}).get("http", {}).get("method")
        or event.get("httpMethod")
        or "GET"
    ).upper()
    path = (
        event.get("requestContext", {}).get("http", {}).get("path")
        or event.get("rawPath")
        or event.get("path")
        or "/"
    )
    qs = event.get("queryStringParameters") or {}
    body = _parse_body(event)

    try:
        if method == "POST" and path.endswith("/subscribe"):
            return _subscribe(body, store, settings)
        if method == "GET" and path.endswith("/confirm"):
            return _confirm(qs.get("token", ""), store, settings)
        if method == "GET" and path.endswith("/unsubscribe"):
            return _unsubscribe(qs.get("token", ""), store, settings)
        if method == "POST" and path.endswith("/preferences"):
            return _update_preferences(body, store, settings)
        if method == "GET" and path.endswith("/preferences"):
            return _read_preferences(qs.get("token", ""), store, settings)
        return _resp(404, {"error": "not found"})
    except _BadRequest as e:
        return _resp(400, {"error": str(e)})
    except TokenError as e:
        return _resp(401, {"error": f"invalid token: {e}"})
    except Exception:
        log.exception("api handler crashed")
        return _resp(500, {"error": "internal error"})


# ---------------- routes ----------------

def _subscribe(body: dict, store: Store, settings: Settings) -> dict:
    email = _require_email(body.get("email"))
    prefs = _validate_prefs(body, partial=True)

    existing = store.get_user(email)
    if existing and existing.active:
        # Idempotent: silently re-send confirmation isn't useful — just say ok.
        return _resp(200, {"status": "already_subscribed"})

    user = existing or User(email=email)
    _apply_prefs(user, prefs)
    user.active = False
    store.put_user(user)

    token = make_token(email, PURPOSE_CONFIRM, settings.token_secret, ttl=2 * 24 * 3600)
    confirm_url = f"{settings.api_url}/confirm?token={token}"
    send_confirmation(
        to_email=email,
        confirm_url=confirm_url,
        sender=settings.ses_sender,
        region=settings.aws_region,
    )
    return _resp(200, {"status": "confirmation_sent"})


def _confirm(token: str, store: Store, settings: Settings) -> dict:
    email = verify_token(token, PURPOSE_CONFIRM, settings.token_secret)
    user = store.get_user(email)
    if not user:
        raise _BadRequest("no pending subscription for this email")
    user.active = True
    store.put_user(user)
    return _html_resp(
        f"<h2>Subscribed.</h2><p>{email} is confirmed. Daily digests start tomorrow.</p>"
        f"<p><a href=\"{settings.site_url}\">Back to settings</a></p>"
    )


def _unsubscribe(token: str, store: Store, settings: Settings) -> dict:
    email = verify_token(token, PURPOSE_UNSUBSCRIBE, settings.token_secret)
    store.delete_user(email)
    return _html_resp(f"<h2>Unsubscribed.</h2><p>{email} removed. Sorry to see you go.</p>")


def _read_preferences(token: str, store: Store, settings: Settings) -> dict:
    email = verify_token(token, PURPOSE_MANAGE, settings.token_secret)
    user = store.get_user(email)
    if not user:
        raise _BadRequest("not subscribed")
    return _resp(200, {
        "email": user.email,
        "topics": user.topics,
        "keywords": user.keywords,
        "num_papers": user.num_papers,
        "send_hour_utc": user.send_hour_utc,
        "half_life_days": user.half_life_days,
        "active": user.active,
    })


def _update_preferences(body: dict, store: Store, settings: Settings) -> dict:
    token = body.get("token", "")
    email = verify_token(token, PURPOSE_MANAGE, settings.token_secret)
    user = store.get_user(email)
    if not user:
        raise _BadRequest("not subscribed")
    _apply_prefs(user, _validate_prefs(body, partial=True))
    store.put_user(user)
    return _resp(200, {"status": "updated"})


# ---------------- helpers ----------------

class _BadRequest(Exception):
    pass


def _validate_prefs(body: dict, partial: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "topics" in body:
        topics = [str(t).lower().strip() for t in body["topics"] or []]
        bad = [t for t in topics if t not in ALLOWED_TOPICS]
        if bad:
            raise _BadRequest(f"unknown topics: {bad}")
        if not topics and not partial:
            raise _BadRequest("at least one topic required")
        out["topics"] = topics or list(ALLOWED_TOPICS)
    if "keywords" in body:
        kws = [str(k).strip() for k in (body["keywords"] or []) if str(k).strip()]
        if len(kws) > 25:
            raise _BadRequest("max 25 keywords")
        out["keywords"] = kws
    if "num_papers" in body:
        n = int(body["num_papers"])
        if not 1 <= n <= 10:
            raise _BadRequest("num_papers must be 1-10")
        out["num_papers"] = n
    if "send_hour_utc" in body:
        h = int(body["send_hour_utc"])
        if not 0 <= h <= 23:
            raise _BadRequest("send_hour_utc must be 0-23")
        out["send_hour_utc"] = h
    if "half_life_days" in body:
        hl = float(body["half_life_days"])
        if not 1.0 <= hl <= 180.0:
            raise _BadRequest("half_life_days must be 1-180")
        out["half_life_days"] = hl
    return out


def _apply_prefs(user: User, prefs: dict[str, Any]) -> None:
    user.topics = prefs.get("topics", user.topics or list(ALLOWED_TOPICS))
    user.keywords = prefs.get("keywords", user.keywords)
    user.num_papers = prefs.get("num_papers", user.num_papers or DEFAULT_NUM_PAPERS)
    user.send_hour_utc = prefs.get("send_hour_utc", user.send_hour_utc or DEFAULT_SEND_HOUR_UTC)
    user.half_life_days = prefs.get("half_life_days", user.half_life_days or DEFAULT_WEIGHTS["half_life_days"])


def _require_email(value) -> str:
    if not value or not isinstance(value, str) or not EMAIL_RE.match(value.strip()):
        raise _BadRequest("valid email required")
    return value.strip().lower()


def _parse_body(event: dict) -> dict:
    raw = event.get("body")
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except Exception:
        raise _BadRequest("body must be JSON")


def _resp(status: int, payload: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps(payload),
    }


def _html_resp(body_html: str) -> dict:
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "text/html; charset=utf-8"},
        "body": f"<!doctype html><meta charset=utf-8><body style=\"font-family:system-ui;max-width:520px;margin:64px auto;padding:0 16px\">{body_html}</body>",
    }
