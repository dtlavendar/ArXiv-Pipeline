"""Runtime configuration. All values come from env vars so the same code runs
locally and in Lambda."""
from __future__ import annotations

import os
from dataclasses import dataclass


# Map user-facing topic names to arXiv categories. "llm" intentionally pulls
# from cs.LG and cs.CL because LLM is not a real arXiv category — keyword
# scoring downstream surfaces the LLM-relevant ones.
TOPIC_CATEGORIES: dict[str, list[str]] = {
    "ai": ["cs.AI"],
    "nlp": ["cs.CL"],
    "llm": ["cs.LG", "cs.CL"],
}

LLM_KEYWORDS = (
    "llm", "large language model", "language model", "transformer",
    "gpt", "instruction tuning", "rlhf", "in-context learning",
    "chain-of-thought", "mixture of experts", "moe", "fine-tuning",
)


@dataclass(frozen=True)
class Settings:
    users_table: str
    sent_table: str
    ses_sender: str
    site_url: str
    api_url: str
    token_secret: str
    candidate_pool_size: int
    semantic_scholar_api_key: str | None
    aws_region: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            users_table=os.environ.get("USERS_TABLE", "ArxivDigestUsers"),
            sent_table=os.environ.get("SENT_TABLE", "ArxivDigestSentPapers"),
            ses_sender=os.environ.get("SES_SENDER", "digest@example.com"),
            site_url=os.environ.get("SITE_URL", "http://localhost:8000"),
            api_url=os.environ.get("API_URL", "http://localhost:8001"),
            token_secret=os.environ.get("TOKEN_SECRET", "dev-only-change-me"),
            candidate_pool_size=int(os.environ.get("CANDIDATE_POOL", "150")),
            semantic_scholar_api_key=os.environ.get("S2_API_KEY") or None,
            aws_region=os.environ.get("AWS_REGION", "us-east-1"),
        )


# Default scoring weights — overridable per user.
DEFAULT_WEIGHTS = {
    "w_cite": 0.5,
    "w_influential": 1.0,
    "w_recency": 1.0,
    "w_keyword": 0.3,
    "half_life_days": 14.0,
}

DEFAULT_NUM_PAPERS = 3
DEFAULT_SEND_HOUR_UTC = 13  # ~9am EST
LOOKBACK_DAYS = 60          # widest window the scorer will consider
