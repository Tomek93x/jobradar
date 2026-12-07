from collections.abc import Sequence
from typing import Any

import httpx

from jobradar.embeddings.base import EmbeddingError, l2_normalize
from jobradar.models import EMBEDDING_DIM

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiEmbeddingProvider:
    """Gemini embeddings over the REST `batchEmbedContents` endpoint (no SDK dependency).

    gemini-embedding-001 returns non-normalised vectors for dimensions below 3072,
    so every vector is L2-normalised here.
    """

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gemini-embedding-001",
        dimensions: int = EMBEDDING_DIM,
        task_type: str = "SEMANTIC_SIMILARITY",
        batch_size: int = 100,
        client: httpx.AsyncClient | None = None,
        timeout: float = 30.0,
    ) -> None:
        if not api_key:
            raise ValueError("Gemini API key is empty")
        self._model = model
        self._dimensions = dimensions
        self._task_type = task_type
        self._batch_size = batch_size
        self._client = client or httpx.AsyncClient(base_url=GEMINI_API_BASE, timeout=timeout)
        self._headers = {"x-goog-api-key": api_key}

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def _request_body(self, texts: Sequence[str]) -> dict[str, Any]:
        return {
            "requests": [
                {
                    "model": f"models/{self._model}",
                    "content": {"parts": [{"text": text}]},
                    # Top-level fields: verified live (Dec 2026) that the API honours these,
                    # while the same fields nested in "embedContentConfig" are silently
                    # ignored (3072-d vectors come back).
                    "taskType": self._task_type,
                    "outputDimensionality": self._dimensions,
                }
                for text in texts
            ]
        }

    async def _embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        try:
            response = await self._client.post(
                f"/models/{self._model}:batchEmbedContents",
                json=self._request_body(texts),
                headers=self._headers,
            )
        except httpx.HTTPError as exc:
            raise EmbeddingError(f"Gemini request failed: {exc!r}", retryable=True) from exc

        if response.status_code != 200:
            retryable = response.status_code == 429 or response.status_code >= 500
            raise EmbeddingError(
                f"Gemini returned HTTP {response.status_code}: {response.text[:300]}",
                retryable=retryable,
            )

        try:
            embeddings = response.json()["embeddings"]
            vectors = [[float(x) for x in item["values"]] for item in embeddings]
        except (ValueError, KeyError, TypeError) as exc:
            raise EmbeddingError(f"Unexpected Gemini response: {exc!r}") from exc

        if len(vectors) != len(texts):
            raise EmbeddingError(f"Gemini returned {len(vectors)} vectors for {len(texts)} texts")
        if any(len(v) != self._dimensions for v in vectors):
            raise EmbeddingError(f"Gemini returned vectors not of length {self._dimensions}")
        return [l2_normalize(v) for v in vectors]

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        result: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            result.extend(await self._embed_batch(texts[start : start + self._batch_size]))
        return result

    async def aclose(self) -> None:
        await self._client.aclose()
