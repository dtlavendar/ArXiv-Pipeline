"""Render and send digest emails via SES."""
from __future__ import annotations

import html
import logging
from datetime import datetime, timezone

from .scoring import Scored
from .tokens import PURPOSE_MANAGE, PURPOSE_UNSUBSCRIBE, make_token

log = logging.getLogger(__name__)


def send_digest(
    *,
    to_email: str,
    picks: list[Scored],
    sender: str,
    site_url: str,
    api_url: str,
    token_secret: str,
    region: str,
    dry_run: bool = False,
) -> None:
    today = datetime.now(timezone.utc).strftime("%a %b %d, %Y")
    subject = f"arXiv digest · {today} · {len(picks)} picks"

    unsub_token = make_token(to_email, PURPOSE_UNSUBSCRIBE, token_secret)
    manage_token = make_token(to_email, PURPOSE_MANAGE, token_secret)
    unsub_url = f"{api_url}/unsubscribe?token={unsub_token}"
    manage_url = f"{site_url}/?token={manage_token}"

    html_body = _render_html(picks, manage_url, unsub_url)
    text_body = _render_text(picks, manage_url, unsub_url)

    if dry_run:
        print(f"--- DIGEST for {to_email} ---")
        print(text_body)
        return

    import boto3
    ses = boto3.client("ses", region_name=region)
    ses.send_email(
        Source=sender,
        Destination={"ToAddresses": [to_email]},
        Message={
            "Subject": {"Data": subject, "Charset": "UTF-8"},
            "Body": {
                "Html": {"Data": html_body, "Charset": "UTF-8"},
                "Text": {"Data": text_body, "Charset": "UTF-8"},
            },
        },
    )
    log.info("sent digest to %s (%d papers)", to_email, len(picks))


def send_confirmation(
    *,
    to_email: str,
    confirm_url: str,
    sender: str,
    region: str,
    dry_run: bool = False,
) -> None:
    subject = "Confirm your arXiv digest subscription"
    text = (
        "Click to confirm your daily arXiv digest:\n\n"
        f"{confirm_url}\n\n"
        "If you didn't request this, ignore this email."
    )
    html_body = (
        f"<p>Click to confirm your daily arXiv digest:</p>"
        f"<p><a href=\"{html.escape(confirm_url)}\">Confirm subscription</a></p>"
        f"<p style=\"color:#888;font-size:12px\">If you didn't request this, ignore this email.</p>"
    )
    if dry_run:
        print(f"--- CONFIRM email for {to_email} ---\n{text}")
        return
    import boto3
    ses = boto3.client("ses", region_name=region)
    ses.send_email(
        Source=sender,
        Destination={"ToAddresses": [to_email]},
        Message={
            "Subject": {"Data": subject, "Charset": "UTF-8"},
            "Body": {
                "Html": {"Data": html_body, "Charset": "UTF-8"},
                "Text": {"Data": text, "Charset": "UTF-8"},
            },
        },
    )


def _render_text(picks: list[Scored], manage_url: str, unsub_url: str) -> str:
    lines = ["Today's arXiv picks", "===================", ""]
    for i, s in enumerate(picks, 1):
        p = s.paper
        lines.append(f"{i}. {p.title}")
        lines.append(f"   {', '.join(p.authors[:4])}{' et al.' if len(p.authors) > 4 else ''}")
        lines.append(f"   {p.primary_category} · {p.age_days:.1f}d old · "
                     f"{s.s2.citations} citations ({s.s2.influential} influential) · "
                     f"score {s.score:.2f}")
        if s.s2.tldr:
            lines.append(f"   TL;DR: {s.s2.tldr}")
        lines.append(f"   {p.abs_url}")
        lines.append("")
    lines.append(f"Manage preferences: {manage_url}")
    lines.append(f"Unsubscribe: {unsub_url}")
    return "\n".join(lines)


def _render_html(picks: list[Scored], manage_url: str, unsub_url: str) -> str:
    items = []
    for i, s in enumerate(picks, 1):
        p = s.paper
        authors = ", ".join(p.authors[:4]) + (" et al." if len(p.authors) > 4 else "")
        tldr_html = (
            f"<p style=\"margin:6px 0;color:#333\"><b>TL;DR.</b> {html.escape(s.s2.tldr)}</p>"
            if s.s2.tldr else ""
        )
        items.append(f"""
        <li style="margin-bottom:24px">
          <div style="font-size:16px;font-weight:600">
            {i}. <a href="{html.escape(p.abs_url)}" style="color:#0a58ca;text-decoration:none">{html.escape(p.title)}</a>
          </div>
          <div style="color:#555;font-size:13px;margin-top:2px">{html.escape(authors)}</div>
          <div style="color:#888;font-size:12px;margin-top:2px">
            {html.escape(p.primary_category)} · {p.age_days:.1f}d old ·
            {s.s2.citations} citations ({s.s2.influential} influential) ·
            score {s.score:.2f}
          </div>
          {tldr_html}
          <div style="margin-top:6px;font-size:13px">
            <a href="{html.escape(p.abs_url)}">abstract</a> ·
            <a href="{html.escape(p.pdf_url)}">PDF</a>
          </div>
        </li>""")
    return f"""<!doctype html>
<html><body style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;max-width:680px;margin:24px auto;padding:0 16px;color:#111">
  <h2 style="margin:0 0 16px">Today's arXiv picks</h2>
  <ol style="padding-left:20px;margin:0">{''.join(items)}</ol>
  <hr style="border:none;border-top:1px solid #eee;margin:24px 0">
  <p style="font-size:12px;color:#888">
    <a href="{html.escape(manage_url)}">manage preferences</a> ·
    <a href="{html.escape(unsub_url)}">unsubscribe</a>
  </p>
</body></html>"""
