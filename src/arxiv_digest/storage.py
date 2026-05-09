"""DynamoDB-backed user + sent-paper store.

Schema:
  Users:       PK=email (S)
  SentPaper:   PK=email (S), SK=arxiv_id (S), TTL=expires_at (N)
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .config import (
    DEFAULT_NUM_PAPERS,
    DEFAULT_SEND_HOUR_UTC,
    DEFAULT_WEIGHTS,
)

SENT_TTL_SECONDS = 90 * 24 * 3600


@dataclass
class User:
    email: str
    topics: list[str] = field(default_factory=lambda: ["ai", "nlp", "llm"])
    keywords: list[str] = field(default_factory=list)
    num_papers: int = DEFAULT_NUM_PAPERS
    send_hour_utc: int = DEFAULT_SEND_HOUR_UTC
    half_life_days: float = DEFAULT_WEIGHTS["half_life_days"]
    active: bool = False
    created_at: int = field(default_factory=lambda: int(time.time()))

    def weights(self) -> dict[str, float]:
        w = dict(DEFAULT_WEIGHTS)
        w["half_life_days"] = float(self.half_life_days)
        return w


class Store:
    def __init__(self, users_table: str, sent_table: str, region: str):
        import boto3  # lazy: keeps local CLI usable without boto3 installed
        self._ddb = boto3.resource("dynamodb", region_name=region)
        self.users = self._ddb.Table(users_table)
        self.sent = self._ddb.Table(sent_table)

    # ---- users ----
    def get_user(self, email: str) -> User | None:
        resp = self.users.get_item(Key={"email": email.lower()})
        item = resp.get("Item")
        return _user_from_item(item) if item else None

    def put_user(self, user: User) -> None:
        item = asdict(user)
        item["email"] = item["email"].lower()
        item["half_life_days"] = str(item["half_life_days"])  # Decimal-safe
        self.users.put_item(Item=item)

    def delete_user(self, email: str) -> None:
        self.users.delete_item(Key={"email": email.lower()})

    def iter_active_users_for_hour(self, hour_utc: int):
        """Scan is fine here; subscriber count is small and runs hourly."""
        kwargs: dict[str, Any] = {
            "FilterExpression": "active = :a AND send_hour_utc = :h",
            "ExpressionAttributeValues": {":a": True, ":h": hour_utc},
        }
        while True:
            resp = self.users.scan(**kwargs)
            for item in resp.get("Items", []):
                yield _user_from_item(item)
            if "LastEvaluatedKey" not in resp:
                return
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    # ---- sent papers ----
    def already_sent(self, email: str) -> set[str]:
        from boto3.dynamodb.conditions import Key
        email = email.lower()
        out: set[str] = set()
        kwargs: dict[str, Any] = {"KeyConditionExpression": Key("email").eq(email)}
        while True:
            resp = self.sent.query(**kwargs)
            for it in resp.get("Items", []):
                out.add(it["arxiv_id"])
            if "LastEvaluatedKey" not in resp:
                return out
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    def mark_sent(self, email: str, arxiv_ids: list[str]) -> None:
        email = email.lower()
        expires = int(time.time()) + SENT_TTL_SECONDS
        with self.sent.batch_writer() as batch:
            for aid in arxiv_ids:
                batch.put_item(Item={
                    "email": email,
                    "arxiv_id": aid,
                    "expires_at": expires,
                })


def _user_from_item(item: dict[str, Any]) -> User:
    return User(
        email=item["email"],
        topics=list(item.get("topics") or []),
        keywords=list(item.get("keywords") or []),
        num_papers=int(item.get("num_papers", DEFAULT_NUM_PAPERS)),
        send_hour_utc=int(item.get("send_hour_utc", DEFAULT_SEND_HOUR_UTC)),
        half_life_days=float(item.get("half_life_days", DEFAULT_WEIGHTS["half_life_days"])),
        active=bool(item.get("active", False)),
        created_at=int(item.get("created_at", time.time())),
    )
