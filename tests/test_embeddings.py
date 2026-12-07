import json
import math
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from jobradar.config import Settings
from jobradar.embeddings import (
    EmbeddingError,
    FakeEmbeddingProvider,
    GeminiEmbeddingProvider,
    create_embedding_provider,
    l2_normalize,
)
from jobradar.models import EMBEDDING_DIM


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))  # inputs are unit vectors


# --- helpers ---


def test_l2_normalize() -> None:
    assert l2_normalize([3.0, 4.0]) == [0.6, 0.8]
    with pytest.raises(EmbeddingError):
        l2_normalize([0.0, 0.0])


# --- fake provider ---


async def test_fake_provider_is_deterministic_and_normalised() -> None:
    provider = FakeEmbeddingProvider()

    first, second = await provider.embed(["Python FastAPI", "Python FastAPI"])

    assert len(first) == EMBEDDING_DIM
    assert first == second
    assert math.isclose(sum(x * x for x in first), 1.0)


async def test_fake_provider_ranks_overlapping_texts_higher() -> None:
    provider = FakeEmbeddingProvider()
    cv, backend, gamedev = await provider.embed(
        [
            "python fastapi postgresql backend developer",
            "backend developer python postgresql",
            "unity c# game artist animation",
        ]
    )
    assert cosine(cv, backend) > cosine(cv, gamedev)


async def test_fake_provider_handles_empty_text() -> None:
    (vector,) = await FakeEmbeddingProvider(dimensions=8).embed([""])
    assert vector == [1.0, 0, 0, 0, 0, 0, 0, 0]


# --- gemini provider ---


def gemini_with(
    handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any
) -> GeminiEmbeddingProvider:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://gemini.test/v1beta"
    )
    return GeminiEmbeddingProvider("secret-key", client=client, dimensions=4, **kwargs)


def ok_response(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    return httpx.Response(
        200, json={"embeddings": [{"values": [3.0, 0.0, 4.0, 0.0]} for _ in body["requests"]]}
    )


async def test_gemini_sends_expected_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok_response(request)

    vectors = await gemini_with(handler).embed(["CV text"])

    request = seen[0]
    assert request.method == "POST"
    assert request.url.path == "/v1beta/models/gemini-embedding-001:batchEmbedContents"
    assert request.headers["x-goog-api-key"] == "secret-key"
    assert "secret-key" not in str(request.url)
    assert json.loads(request.content) == {
        "requests": [
            {
                "model": "models/gemini-embedding-001",
                "content": {"parts": [{"text": "CV text"}]},
                "embedContentConfig": {
                    "taskType": "SEMANTIC_SIMILARITY",
                    "outputDimensionality": 4,
                    "autoTruncate": True,
                },
            }
        ]
    }
    assert vectors == [[0.6, 0.0, 0.8, 0.0]]  # normalised


async def test_gemini_splits_large_inputs_into_batches() -> None:
    batch_sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        batch_sizes.append(len(json.loads(request.content)["requests"]))
        return ok_response(request)

    vectors = await gemini_with(handler, batch_size=2).embed(["a", "b", "c", "d", "e"])

    assert batch_sizes == [2, 2, 1]
    assert len(vectors) == 5


@pytest.mark.parametrize(
    ("status", "retryable"), [(429, True), (500, True), (503, True), (400, False), (403, False)]
)
async def test_gemini_http_errors(status: int, retryable: bool) -> None:
    provider = gemini_with(lambda _: httpx.Response(status, text="boom"))

    with pytest.raises(EmbeddingError) as exc_info:
        await provider.embed(["x"])

    assert exc_info.value.retryable is retryable
    assert str(status) in str(exc_info.value)


async def test_gemini_network_error_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(EmbeddingError) as exc_info:
        await gemini_with(handler).embed(["x"])
    assert exc_info.value.retryable is True


@pytest.mark.parametrize(
    "payload",
    [
        {"unexpected": []},
        {"embeddings": []},  # count mismatch
        {"embeddings": [{"values": [1.0, 2.0]}]},  # wrong dimension
    ],
)
async def test_gemini_rejects_malformed_responses(payload: dict[str, Any]) -> None:
    provider = gemini_with(lambda _: httpx.Response(200, json=payload))
    with pytest.raises(EmbeddingError):
        await provider.embed(["x"])


def test_gemini_requires_api_key() -> None:
    with pytest.raises(ValueError):
        GeminiEmbeddingProvider("")


# --- factory / settings ---


def test_factory_returns_fake_by_default() -> None:
    assert isinstance(create_embedding_provider(Settings(_env_file=None)), FakeEmbeddingProvider)


async def test_factory_builds_gemini_from_settings() -> None:
    settings = Settings(_env_file=None, embedding_provider="gemini", gemini_api_key=SecretStr("k"))
    provider = create_embedding_provider(settings)
    assert isinstance(provider, GeminiEmbeddingProvider)
    await provider.aclose()


def test_factory_requires_key_for_gemini() -> None:
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        create_embedding_provider(Settings(_env_file=None, embedding_provider="gemini"))


def test_empty_api_key_in_env_means_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOBRADAR_GEMINI_API_KEY", "")
    assert Settings(_env_file=None).gemini_api_key is None
