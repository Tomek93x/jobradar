"""Opt-in smoke test against the real Gemini API.

Runs only with JOBRADAR_GEMINI_LIVE_TEST=1 and a key in JOBRADAR_GEMINI_API_KEY (or .env).
"""

import os

import pytest

from jobradar.config import Settings
from jobradar.embeddings import create_embedding_provider
from jobradar.models import EMBEDDING_DIM

pytestmark = pytest.mark.skipif(
    os.environ.get("JOBRADAR_GEMINI_LIVE_TEST") != "1",
    reason="live Gemini test; set JOBRADAR_GEMINI_LIVE_TEST=1 to run",
)


async def test_gemini_returns_normalised_vectors_of_expected_dimension() -> None:
    provider = create_embedding_provider(Settings(embedding_provider="gemini"))
    try:
        cv, python_offer, artist_offer = await provider.embed(
            [
                "Python backend developer: FastAPI, PostgreSQL, Docker",
                "Senior Python Developer: FastAPI i PostgreSQL, praca zdalna",
                "Grafik 3D do gier: Maya, animacja postaci",
            ]
        )
    finally:
        await provider.aclose()

    assert len(cv) == EMBEDDING_DIM
    assert sum(x * x for x in cv) == pytest.approx(1.0)

    def dot(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b, strict=True))

    # Cross-lingual: a Polish Python offer is closer to an English Python CV than a 3D artist.
    assert dot(cv, python_offer) > dot(cv, artist_offer)
