"""Thin client for the arXiv Atom API."""
from __future__ import annotations

import logging
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

log = logging.getLogger(__name__)

ARXIV_ENDPOINT = "http://export.arxiv.org/api/query"
NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


@dataclass
class Paper:
    arxiv_id: str          # bare id, e.g. "2401.12345"
    title: str
    summary: str
    authors: list[str]
    categories: list[str]
    primary_category: str
    published: datetime
    abs_url: str
    pdf_url: str

    @property
    def age_days(self) -> float:
        return (datetime.now(timezone.utc) - self.published).total_seconds() / 86400.0


def fetch_recent(categories: list[str], lookback_days: int, max_results: int = 150) -> list[Paper]:
    """Fetch recent papers in any of the given categories, newest first.

    arXiv's `submittedDate:[YYYYMMDDHHMM TO YYYYMMDDHHMM]` filter would be
    nicer but is unreliable; we sort by submittedDate and trim client-side.
    """
    if not categories:
        return []
    cat_query = "+OR+".join(f"cat:{c}" for c in categories)
    params = {
        "search_query": cat_query,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "max_results": str(max_results),
    }
    # arXiv expects + as the OR separator un-encoded, so build manually.
    query = "&".join(
        f"{k}={urllib.parse.quote_plus(v) if k != 'search_query' else v}"
        for k, v in params.items()
    )
    url = f"{ARXIV_ENDPOINT}?{query}"
    log.info("arxiv fetch %s", url)

    raw = _http_get(url)
    root = ET.fromstring(raw)
    cutoff_age = lookback_days

    out: list[Paper] = []
    for entry in root.findall("a:entry", NS):
        paper = _parse_entry(entry)
        if paper is None:
            continue
        if paper.age_days > cutoff_age:
            continue
        out.append(paper)
    return out


def _parse_entry(entry: ET.Element) -> Paper | None:
    raw_id = _text(entry, "a:id")
    if not raw_id:
        return None
    # id looks like http://arxiv.org/abs/2401.12345v2 — strip version + prefix
    arxiv_id = raw_id.rsplit("/", 1)[-1].split("v")[0]

    title = _text(entry, "a:title", "").strip().replace("\n", " ")
    summary = _text(entry, "a:summary", "").strip().replace("\n", " ")
    published_str = _text(entry, "a:published")
    if not published_str:
        return None
    published = datetime.fromisoformat(published_str.replace("Z", "+00:00"))

    authors = [
        _text(a, "a:name", "").strip()
        for a in entry.findall("a:author", NS)
    ]
    authors = [a for a in authors if a]

    primary_el = entry.find("arxiv:primary_category", NS)
    primary = primary_el.attrib.get("term", "") if primary_el is not None else ""
    cats = [c.attrib.get("term", "") for c in entry.findall("a:category", NS)]

    abs_url, pdf_url = "", ""
    for link in entry.findall("a:link", NS):
        rel = link.attrib.get("rel")
        href = link.attrib.get("href", "")
        ltype = link.attrib.get("type", "")
        if rel == "alternate":
            abs_url = href
        elif ltype == "application/pdf":
            pdf_url = href
    if not pdf_url:
        pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    if not abs_url:
        abs_url = f"https://arxiv.org/abs/{arxiv_id}"

    return Paper(
        arxiv_id=arxiv_id,
        title=title,
        summary=summary,
        authors=authors,
        categories=cats,
        primary_category=primary,
        published=published,
        abs_url=abs_url,
        pdf_url=pdf_url,
    )


def _text(el: ET.Element, path: str, default: str = "") -> str:
    found = el.find(path, NS)
    return (found.text or default) if found is not None and found.text else default


def _http_get(url: str, retries: int = 3) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "arxiv-digest/0.1"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.read()
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(1.5 ** attempt)
    raise RuntimeError(f"arXiv fetch failed: {last_err}")
