"""Score papers by combining recency, citations, and keyword match."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .arxiv_client import Paper
from .config import LLM_KEYWORDS
from .semantic_scholar import S2Data


@dataclass
class Scored:
    paper: Paper
    score: float
    breakdown: dict[str, float]
    s2: S2Data


def score_papers(
    papers: list[Paper],
    s2_data: dict[str, S2Data],
    weights: dict[str, float],
    user_keywords: list[str],
    include_llm_boost: bool,
) -> list[Scored]:
    """Returns papers sorted descending by score."""
    half_life = max(weights.get("half_life_days", 14.0), 0.5)
    keyword_terms = _normalize_terms(user_keywords)
    if include_llm_boost:
        keyword_terms = list({*keyword_terms, *LLM_KEYWORDS})

    scored: list[Scored] = []
    for p in papers:
        s2 = s2_data.get(p.arxiv_id, S2Data())

        cite_term = math.log1p(s2.citations)
        infl_term = math.log1p(s2.influential)
        recency_term = math.exp(-p.age_days / half_life)
        keyword_term = _keyword_score(p, keyword_terms)

        total = (
            weights["w_cite"] * cite_term
            + weights["w_influential"] * infl_term
            + weights["w_recency"] * recency_term
            + weights["w_keyword"] * keyword_term
        )
        scored.append(
            Scored(
                paper=p,
                score=total,
                breakdown={
                    "citations": cite_term,
                    "influential": infl_term,
                    "recency": recency_term,
                    "keyword": keyword_term,
                },
                s2=s2,
            )
        )

    scored.sort(key=lambda s: s.score, reverse=True)
    return scored


def _normalize_terms(terms: list[str]) -> list[str]:
    return [t.strip().lower() for t in terms if t and t.strip()]


def _keyword_score(p: Paper, terms: list[str]) -> float:
    if not terms:
        return 0.0
    title_l = p.title.lower()
    summary_l = p.summary.lower()
    score = 0.0
    for term in terms:
        if not term:
            continue
        # word-boundary match avoids "moe" hitting "moment" etc.
        pattern = re.compile(rf"\b{re.escape(term)}\b")
        title_hits = len(pattern.findall(title_l))
        summary_hits = len(pattern.findall(summary_l))
        score += 3.0 * title_hits + 1.0 * summary_hits
    # Diminishing returns so a keyword spammer can't dominate.
    return math.log1p(score)
