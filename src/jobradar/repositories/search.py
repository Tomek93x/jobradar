"""Hybrid offer search: Postgres full-text search + vector similarity, fused with RRF.

Each side ranks the candidate offers on its own:
- text: `search_vector @@ tsquery`, ordered by `ts_rank_cd` (title > tags > description);
- vector: cosine distance between the offer embedding and the query embedding.

Reciprocal Rank Fusion combines the two lists without calibrating their scores:
score = sum over the lists of 1 / (k + rank). An offer high on both lists wins; one found by
only one side still gets a place. Everything runs in one SQL query (two ranked CTEs and a
FULL OUTER JOIN).
"""

import enum
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ARRAY, REAL, ColumnElement, Select, func, literal, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import SIMPLE_TS_CONFIG, JobOffer

# ts_rank_cd weights for {D, C, B, A}: the description (C) is indexed twice (English and
# simple configs), so it gets a low weight to stay below one match in the tags (B).
RANK_WEIGHTS = [0.05, 0.1, 0.4, 1.0]
RRF_K = 60  # the constant from the original RRF paper (Cormack et al., 2009)
CANDIDATES = 100  # how deep each side's ranking goes
MAX_TERMS = 8
MAX_QUERY_CHARS = 200

_WORD = re.compile(r"\w+", re.UNICODE)


class SearchMode(enum.StrEnum):
    TEXT = "text"
    VECTOR = "vector"
    HYBRID = "hybrid"


@dataclass(frozen=True)
class SearchHit:
    offer_id: int
    score: float
    text_rank: int | None  # 1-based position on the full-text list, None if not on it
    vector_rank: int | None


def query_terms(text: str) -> list[str]:
    """Lowercase words of a search query (at most MAX_TERMS, no tsquery operators)."""
    words = _WORD.findall(text[:MAX_QUERY_CHARS].lower())
    return list(dict.fromkeys(w for w in words if len(w) > 1 or w.isalnum()))[:MAX_TERMS]


def _prefix(term: str) -> str:
    """Prefix lexeme for the simple config, with a light stem for long words.

    No Polish dictionary means no stemming, so "programista" would miss "programisty".
    Cutting two letters off words of 7+ characters and matching the prefix covers most
    Polish (and English) inflection endings at the cost of a few extra matches.
    """
    stem = term[:-2] if len(term) >= 7 else term
    return f"{stem}:*"


def text_query(text: str) -> ColumnElement[Any] | None:
    """tsquery for a search box: every word must match (English stemming OR prefix)."""
    terms = query_terms(text)
    if not terms:
        return None
    english = func.plainto_tsquery("english", " ".join(terms))
    simple = func.to_tsquery(SIMPLE_TS_CONFIG, " & ".join(_prefix(t) for t in terms))
    return english.op("||")(simple)


def any_terms_query(terms: Sequence[str]) -> ColumnElement[Any] | None:
    """tsquery matching any of the terms (e.g. the technologies of a CV)."""
    words = [w for term in terms for w in query_terms(term)]
    if not words:
        return None
    return func.to_tsquery(SIMPLE_TS_CONFIG, " | ".join(dict.fromkeys(words)))


def _ranked(
    candidates: Select[*tuple[Any, ...]],
    order: ColumnElement[Any],
    where: ColumnElement[Any] | None,
) -> Select[*tuple[Any, ...]]:
    query = candidates.with_only_columns(
        JobOffer.id.label("offer_id"),
        func.row_number().over(order_by=(order, JobOffer.id)).label("rank"),
    )
    if where is not None:
        query = query.where(where)
    return query.order_by(order, JobOffer.id).limit(CANDIDATES)


async def hybrid_search(
    session: AsyncSession,
    candidates: Select[*tuple[Any, ...]],
    *,
    tsquery: ColumnElement[Any] | None,
    vector: Sequence[float] | None,
    mode: SearchMode = SearchMode.HYBRID,
    limit: int | None = None,
) -> list[SearchHit]:
    """Rank `candidates` (a filtered SELECT over JobOffer) for a text and/or vector query.

    `mode` picks one side only (for the evaluation) or both. A side without its query
    (no words, no embedding) is simply left out.
    """
    use_text = tsquery is not None and mode is not SearchMode.VECTOR
    use_vector = vector is not None and mode is not SearchMode.TEXT
    if not use_text and not use_vector:
        return []

    zero = literal(0.0)
    parts = []
    if use_text:
        rank = func.ts_rank_cd(literal(RANK_WEIGHTS, ARRAY(REAL)), JobOffer.search_vector, tsquery)
        parts.append(_ranked(candidates, rank.desc(), JobOffer.search_vector.op("@@")(tsquery)))
    if use_vector:
        distance = JobOffer.embedding.cosine_distance(vector)
        parts.append(_ranked(candidates, distance, JobOffer.embedding.is_not(None)))

    text = parts[0].cte("text_ranked") if use_text else None
    vec = parts[-1].cte("vector_ranked") if use_vector else None
    if text is not None and vec is not None:
        offer_id = func.coalesce(text.c.offer_id, vec.c.offer_id)
        score = func.coalesce(1.0 / (RRF_K + text.c.rank), zero) + func.coalesce(
            1.0 / (RRF_K + vec.c.rank), zero
        )
        query = select(
            offer_id.label("offer_id"), score.label("score"), text.c.rank, vec.c.rank
        ).select_from(text.join(vec, text.c.offer_id == vec.c.offer_id, full=True))
    else:
        only = text if text is not None else vec
        assert only is not None
        none = literal(None)
        query = select(
            only.c.offer_id,
            (1.0 / (RRF_K + only.c.rank)).label("score"),
            only.c.rank if only is text else none,
            only.c.rank if only is vec else none,
        )
    query = query.order_by(literal_column("score").desc(), literal_column("offer_id"))
    if limit is not None:
        query = query.limit(limit)
    rows = (await session.execute(query)).all()
    return [SearchHit(int(r[0]), float(r[1]), r[2], r[3]) for r in rows]
