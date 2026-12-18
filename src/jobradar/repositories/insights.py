"""CV gap analysis: technologies most frequent in the offers matched to a CV."""

from dataclasses import dataclass

from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import CV, PUBLIC_SOURCES, JobOffer
from jobradar.skills.extraction import CvSkills
from jobradar.visibility import visible_offers


@dataclass(frozen=True)
class SkillShare:
    name: str
    offers: int
    percent: int
    in_cv: bool


@dataclass(frozen=True)
class GapAnalysis:
    analysed: int  # offers taken into account (best matches with extracted skills)
    missing: list[SkillShare]  # most frequent first, not in the CV
    present: list[SkillShare]  # most frequent first, already in the CV


async def skill_frequencies(
    session: AsyncSession, cv_id: int, top_n: int, *, real_only: bool, private: bool
) -> tuple[int, list[tuple[str, int]]]:
    """How many of the CV's `top_n` best-matching offers mention each technology.

    One query: the nearest offers in a CTE, unnested with jsonb_array_elements_text and
    counted; the number of analysed offers comes from a scalar subquery on the same CTE.
    """
    cv_vector = select(CV.embedding).where(CV.id == cv_id).scalar_subquery()
    top = (
        select(JobOffer.id, JobOffer.skills)
        .where(
            JobOffer.embedding.is_not(None),
            JobOffer.expired_at.is_(None),
            JobOffer.skills.is_not(None),
            visible_offers(private),
        )
        .order_by(JobOffer.embedding.cosine_distance(cv_vector), JobOffer.id)
        .limit(top_n)
    )
    if real_only:
        top = top.where(JobOffer.source.not_in(PUBLIC_SOURCES))
    nearest = top.cte("nearest")
    skill = func.jsonb_array_elements_text(nearest.c.skills).table_valued("value").render_derived()
    analysed = select(func.count()).select_from(nearest).scalar_subquery()
    rows = (
        await session.execute(
            select(skill.c.value, func.count(func.distinct(nearest.c.id)), analysed)
            .select_from(nearest)
            .join(skill, true())
            .group_by(skill.c.value)
            .order_by(func.count(func.distinct(nearest.c.id)).desc(), skill.c.value)
        )
    ).all()
    total = rows[0][2] if rows else 0
    return total, [(name, count) for name, count, _ in rows]


async def cv_gaps(
    session: AsyncSession,
    cv: CV,
    *,
    private: bool,
    top_n: int = 50,
    real_only: bool = False,
    shown: int = 20,
) -> GapAnalysis:
    analysed, counts = await skill_frequencies(
        session, cv.id, top_n, real_only=real_only, private=private
    )
    have = CvSkills(cv.content)
    shares = [SkillShare(name, n, round(100 * n / analysed), have.has(name)) for name, n in counts]
    return GapAnalysis(
        analysed=analysed,
        missing=[s for s in shares if not s.in_cv][:shown],
        present=[s for s in shares if s.in_cv][:shown],
    )
