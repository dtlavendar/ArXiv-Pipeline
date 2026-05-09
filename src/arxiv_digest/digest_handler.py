"""Lambda entry point for the daily digest.

Triggered hourly by EventBridge. For every active user whose
`send_hour_utc` matches the current UTC hour, run the pipeline.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from . import arxiv_client, semantic_scholar
from .config import LOOKBACK_DAYS, TOPIC_CATEGORIES, Settings
from .email_sender import send_digest
from .scoring import score_papers
from .storage import Store, User

log = logging.getLogger()
log.setLevel(logging.INFO)


def lambda_handler(event, _context):
    settings = Settings.from_env()
    store = Store(settings.users_table, settings.sent_table, settings.aws_region)

    # Allow override from event for manual invocation / testing.
    hour = int(event.get("hour_utc", datetime.now(timezone.utc).hour))
    log.info("digest run for hour=%d", hour)

    sent = 0
    for user in store.iter_active_users_for_hour(hour):
        try:
            _process_user(user, store, settings)
            sent += 1
        except Exception:
            log.exception("failed digest for %s", user.email)
    return {"users_processed": sent, "hour_utc": hour}


def _process_user(user: User, store: Store, settings: Settings) -> None:
    cats = _resolve_categories(user.topics)
    if not cats:
        log.info("user %s has no topics; skipping", user.email)
        return

    papers = arxiv_client.fetch_recent(
        categories=cats,
        lookback_days=LOOKBACK_DAYS,
        max_results=settings.candidate_pool_size,
    )
    if not papers:
        log.info("no candidate papers for %s", user.email)
        return

    s2_data = semantic_scholar.lookup(
        [p.arxiv_id for p in papers],
        api_key=settings.semantic_scholar_api_key,
    )

    scored = score_papers(
        papers=papers,
        s2_data=s2_data,
        weights=user.weights(),
        user_keywords=user.keywords,
        include_llm_boost="llm" in user.topics,
    )

    already = store.already_sent(user.email)
    fresh = [s for s in scored if s.paper.arxiv_id not in already]
    picks = fresh[: user.num_papers]
    if not picks:
        log.info("nothing new to send to %s", user.email)
        return

    send_digest(
        to_email=user.email,
        picks=picks,
        sender=settings.ses_sender,
        site_url=settings.site_url,
        api_url=settings.api_url,
        token_secret=settings.token_secret,
        region=settings.aws_region,
    )
    store.mark_sent(user.email, [p.paper.arxiv_id for p in picks])


def _resolve_categories(topics: list[str]) -> list[str]:
    out: set[str] = set()
    for t in topics:
        for c in TOPIC_CATEGORIES.get(t.lower(), []):
            out.add(c)
    return sorted(out)
