"""Canonical technologies of offers: dictionary first, the LLM only for unknown tags (cached)."""

import logging
import re
import time
from collections.abc import Iterable

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.config import Settings
from jobradar.llm.base import LLMError
from jobradar.models import JobOffer, TechAlias
from jobradar.observability.metrics import LLM_CALL_DURATION, LLM_CALLS, record_llm_usage
from jobradar.skills.dictionary import (
    TECHNOLOGIES,
    find_in_text,
    is_not_technology,
    normalize_tag,
)
from jobradar.skills.normalizer import TagNormalizer

logger = logging.getLogger(__name__)

LLM_BATCH = 50  # tags per LLM call
MAX_TAG_CHARS = 100


def _key(tag: str) -> str:
    return " ".join(tag.lower().split())[:MAX_TAG_CHARS]


def unknown_tags(tags: Iterable[str]) -> set[str]:
    """Tags the dictionary can neither map nor reject: candidates for the LLM."""
    return {
        _key(t) for t in tags if t.strip() and normalize_tag(t) is None and not is_not_technology(t)
    }


async def resolve_unknown(
    session: AsyncSession,
    keys: set[str],
    normalizer: TagNormalizer,
    settings: Settings,
    max_llm_tags: int,
) -> dict[str, str | None]:
    """Canonical names for unknown tags: from the cache, else asked (in batches) and cached.

    Tags left over (budget, LLM error) are absent from the result; callers keep them as-is.
    """
    if not keys:
        return {}
    cached = await session.execute(
        select(TechAlias.raw, TechAlias.canonical).where(TechAlias.raw.in_(keys))
    )
    resolved: dict[str, str | None] = {raw: canonical for raw, canonical in cached}
    missing = sorted(keys - resolved.keys())[:max_llm_tags]
    for start in range(0, len(missing), LLM_BATCH):
        batch = missing[start : start + LLM_BATCH]
        started = time.perf_counter()
        try:
            answer = await normalizer.normalize(batch)
        except LLMError as exc:
            LLM_CALLS.labels("normalize", normalizer.model, "error").inc()
            logger.warning("Tag normalisation failed, tags kept as they are: %s", exc)
            break
        finally:
            LLM_CALL_DURATION.labels("normalize", normalizer.model).observe(
                time.perf_counter() - started
            )
        record_llm_usage(
            "normalize",
            normalizer.model,
            answer.input_tokens,
            answer.output_tokens,
            settings.llm_price_input_usd_per_mtok,
            settings.llm_price_output_usd_per_mtok,
        )
        rows = []
        for raw in batch:
            canonical = answer.mapping.get(raw)
            # The dictionary has the last word on spelling ("postgres" -> "PostgreSQL").
            canonical = (normalize_tag(canonical) or canonical) if canonical else None
            resolved[raw] = canonical
            rows.append({"raw": raw, "canonical": canonical, "model": normalizer.model})
        await session.execute(insert(TechAlias).values(rows).on_conflict_do_nothing())
    return resolved


def offer_skills(offer: JobOffer, resolved: dict[str, str | None]) -> list[str]:
    found = find_in_text(f"{offer.title}\n{offer.description}")
    for tag in offer.technologies or []:
        if not tag.strip() or is_not_technology(tag):
            continue
        canonical = normalize_tag(tag)
        if canonical is None:
            key = _key(tag)
            canonical = resolved[key] if key in resolved else tag.strip()[:MAX_TAG_CHARS]
        if canonical:
            found.add(canonical)
    return sorted(found, key=str.lower)


async def extract_offer_skills(
    session: AsyncSession,
    normalizer: TagNormalizer,
    settings: Settings,
    *,
    batch_size: int = 200,
    max_llm_tags: int = 200,
) -> int:
    """Fill `skills` of offers that have none yet (new or changed); returns how many."""
    offers = (
        await session.scalars(
            select(JobOffer)
            .where(JobOffer.skills.is_(None))
            .order_by(JobOffer.id)
            .limit(batch_size)
        )
    ).all()
    if not offers:
        return 0
    keys = unknown_tags(tag for offer in offers for tag in offer.technologies or [])
    resolved = await resolve_unknown(session, keys, normalizer, settings, max_llm_tags)
    for offer in offers:
        offer.skills = offer_skills(offer, resolved)
    await session.commit()
    return len(offers)


async def reset_offer_skills(session: AsyncSession) -> int:
    """Forget extracted skills (after a dictionary change); the cache of LLM answers stays."""
    result = await session.execute(update(JobOffer).values(skills=None))
    await session.commit()
    return int(getattr(result, "rowcount", 0) or 0)


def cv_skills(text: str) -> set[str]:
    """Technologies in a CV: the dictionary only (the CV is free text, not tags)."""
    return find_in_text(text)


class CvSkills:
    """Answers "does the CV mention this offer technology?".

    Dictionary technologies are matched with their synonyms (k8s = Kubernetes). Offer tags
    the dictionary does not know (kept as written, e.g. "API" or "Gerrit") fall back to a
    case-insensitive whole-word search in the CV, so they are not reported as gaps when the
    CV names them literally.
    """

    def __init__(self, text: str) -> None:
        self._text = text
        self._known = {s.lower() for s in cv_skills(text)}

    def has(self, skill: str) -> bool:
        if skill.lower() in self._known:
            return True
        if skill in TECHNOLOGIES:
            return False
        pattern = rf"(?<![\w+#.]){re.escape(skill)}(?![\w+#])"
        return re.search(pattern, self._text, re.IGNORECASE) is not None
