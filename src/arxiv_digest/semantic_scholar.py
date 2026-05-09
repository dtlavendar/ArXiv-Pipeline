"""Semantic Scholar lookup for citation counts and TLDRs.

Falls back gracefully (returns zeros) when the API is unavailable or
rate-limits us — the scorer treats missing data as "no citation signal".
"""
from __future__ import annotations

import json
import logging
import time
import urllib.request
from dataclasses import dataclass

log = logging.getLogger(__name__)

S2_BATCH = "https://api.semanticscholar.org/graph/v1/paper/batch"
FIELDS = "citationCount,influentialCitationCount,tldr"
BATCH_SIZE = 100  # S2 limit


@dataclass
class S2Data:
    citations: int = 0
    influential: int = 0
    tldr: str | None = None


def lookup(arxiv_ids: list[str], api_key: str | None = None) -> dict[str, S2Data]:
    """Batch-lookup papers by arXiv id. Returns {arxiv_id: S2Data}."""
    if not arxiv_ids:
        return {}
    out: dict[str, S2Data] = {aid: S2Data() for aid in arxiv_ids}
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["x-api-key"] = api_key

    for chunk_start in range(0, len(arxiv_ids), BATCH_SIZE):
        chunk = arxiv_ids[chunk_start : chunk_start + BATCH_SIZE]
        body = json.dumps({"ids": [f"ARXIV:{aid}" for aid in chunk]}).encode()
        url = f"{S2_BATCH}?fields={FIELDS}"
        try:
            data = _post(url, body, headers)
        except Exception as e:  # noqa: BLE001
            log.warning("Semantic Scholar lookup failed (%s); continuing without citations", e)
            continue
        for aid, item in zip(chunk, data):
            if not item:
                continue
            tldr_obj = item.get("tldr") or {}
            out[aid] = S2Data(
                citations=int(item.get("citationCount") or 0),
                influential=int(item.get("influentialCitationCount") or 0),
                tldr=tldr_obj.get("text"),
            )
    return out


def _post(url: str, body: bytes, headers: dict[str, str], retries: int = 3) -> list:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read())
        except Exception as e:  # noqa: BLE001
            last_err = e
            # S2 rate-limits aggressively without a key; back off generously.
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"S2 batch failed: {last_err}")
