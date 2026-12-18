"""Vector search must be exact: filtered-out rows may not push live offers out of the results.

With an approximate HNSW index Postgres takes ~40 nearest candidates (hnsw.ef_search) and
only then applies WHERE: when they are expired or demo offers ("only real"), or dead rows of
rolled-back transactions, live offers silently disappeared. That was the flaky
test_cv_page_lists_matches_with_readable_scale.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar.models import EMBEDDING_DIM, JobOffer
from jobradar.repositories.matching import top_offers_for_cv
from tests.factories import make_company, make_offer, make_user_with_cv


def unit(axis: int, tilt: float = 0.0) -> list[float]:
    vector = [0.0] * EMBEDDING_DIM
    vector[axis] = 1.0
    vector[1] = tilt
    return vector


async def test_live_offers_are_found_behind_many_filtered_out_nearer_ones(
    db_session: AsyncSession,
) -> None:
    cv = await make_user_with_cv(db_session)
    cv.embedding = unit(0)
    company = await make_company(db_session)
    for i in range(80):  # closest to the CV, but expired or demo
        offer = await make_offer(
            db_session, company, title=f"Near {i}", embedding=unit(0, i / 1000)
        )
        offer.source = "manual" if i % 2 else "nofluffjobs"
        if not i % 2:
            offer.expired_at = offer.created_at
    live: list[JobOffer] = []
    for i, axis in enumerate((2, 3, 4)):  # far from the CV, but active and real
        offer = await make_offer(db_session, company, title=f"Live {i}", embedding=unit(axis, 0.5))
        offer.source = "nofluffjobs"
        live.append(offer)
    await db_session.flush()
    # The plan Postgres picks for a big table (or after autovacuum's ANALYZE, which made the
    # old test flaky): order by a vector index, if there is one, rather than sort.
    for setting in ("enable_seqscan", "enable_sort"):
        await db_session.execute(text(f"SET LOCAL {setting} = off"))

    found = await top_offers_for_cv(db_session, cv.id, 20, real_only=True, private=True)

    assert sorted(o.title for o, _ in found) == ["Live 0", "Live 1", "Live 2"]
    everything = await top_offers_for_cv(db_session, cv.id, 50, private=True)
    assert len(everything) == 43  # 40 demo + 3 live; expired never shown
