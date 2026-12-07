import hashlib
import re
from collections.abc import Sequence

from jobradar.embeddings.base import l2_normalize
from jobradar.models import EMBEDDING_DIM

_TOKEN = re.compile(r"\w+", re.UNICODE)


class FakeEmbeddingProvider:
    """Deterministic, offline embeddings for tests and local development.

    Uses the hashing trick on lowercase word tokens: texts sharing words get similar vectors,
    so ranking behaves sensibly without calling any external API.
    """

    def __init__(self, dimensions: int = EMBEDDING_DIM) -> None:
        self._dimensions = dimensions
        self.calls: list[list[str]] = []

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self._dimensions
        for token in _TOKEN.findall(text.lower()):
            digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self._dimensions
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign
        if not any(vector):
            vector[0] = 1.0  # empty text: any fixed non-zero vector
        return l2_normalize(vector)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._embed_one(t) for t in texts]

    async def aclose(self) -> None:
        return None
