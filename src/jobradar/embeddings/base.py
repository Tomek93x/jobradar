import math
from collections.abc import Sequence
from typing import Protocol


class EmbeddingError(Exception):
    """Provider failed to return embeddings.

    `retryable` tells the caller (e.g. a background job) whether trying again later makes sense,
    such as after rate limiting or a server error.
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class EmbeddingProvider(Protocol):
    @property
    def dimensions(self) -> int: ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one L2-normalised vector of length `dimensions` per input text, in order."""
        ...

    async def aclose(self) -> None:
        """Release resources such as HTTP connections."""
        ...


def l2_normalize(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:
        raise EmbeddingError("Cannot normalise a zero vector")
    return [x / norm for x in vector]
