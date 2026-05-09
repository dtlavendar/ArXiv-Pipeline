"""Run the digest pipeline locally without AWS.

  python -m arxiv_digest.local --topics ai,nlp,llm --dry-run

If --email and --no-dry-run are passed and AWS creds are present, it sends
via SES (table writes are still skipped — local mode is read-only)."""
from __future__ import annotations

import argparse
import logging
import sys

from . import arxiv_client, semantic_scholar
from .config import LOOKBACK_DAYS, TOPIC_CATEGORIES, Settings
from .email_sender import send_digest
from .scoring import score_papers
from .storage import User


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local arXiv digest preview.")
    parser.add_argument("--email", default="preview@example.com")
    parser.add_argument("--topics", default="ai,nlp,llm",
                        help="comma-separated: ai, nlp, llm")
    parser.add_argument("--keywords", default="",
                        help="comma-separated keywords to boost")
    parser.add_argument("--num", type=int, default=3)
    parser.add_argument("--half-life", type=float, default=14.0)
    parser.add_argument("--pool", type=int, default=150,
                        help="candidate pool size from arXiv")
    parser.add_argument("--lookback", type=int, default=LOOKBACK_DAYS)
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--no-dry-run", dest="dry_run", action="store_false")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    topics = [t.strip().lower() for t in args.topics.split(",") if t.strip()]
    keywords = [k.strip() for k in args.keywords.split(",") if k.strip()]

    cats = sorted({c for t in topics for c in TOPIC_CATEGORIES.get(t, [])})
    if not cats:
        print(f"no valid topics in {topics!r}", file=sys.stderr)
        return 2

    print(f"Fetching arXiv: categories={cats} lookback={args.lookback}d pool={args.pool}")
    papers = arxiv_client.fetch_recent(cats, args.lookback, args.pool)
    print(f"  → {len(papers)} candidates")

    print("Looking up citations on Semantic Scholar...")
    settings = Settings.from_env()
    s2 = semantic_scholar.lookup([p.arxiv_id for p in papers],
                                  api_key=settings.semantic_scholar_api_key)

    weights = {"w_cite": 0.5, "w_influential": 1.0, "w_recency": 1.0,
               "w_keyword": 0.3, "half_life_days": args.half_life}
    scored = score_papers(
        papers=papers,
        s2_data=s2,
        weights=weights,
        user_keywords=keywords,
        include_llm_boost="llm" in topics,
    )

    user = User(email=args.email, topics=topics, keywords=keywords,
                num_papers=args.num, half_life_days=args.half_life)
    picks = scored[: user.num_papers]

    send_digest(
        to_email=user.email,
        picks=picks,
        sender=settings.ses_sender,
        site_url=settings.site_url,
        api_url=settings.api_url,
        token_secret=settings.token_secret,
        region=settings.aws_region,
        dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
