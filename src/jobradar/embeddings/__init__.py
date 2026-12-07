"""Embedding providers behind one small interface, so the rest of the app is vendor-agnostic."""

from jobradar.embeddings.base import EmbeddingError, EmbeddingProvider, l2_normalize
from jobradar.embeddings.factory import create_embedding_provider
from jobradar.embeddings.fake import FakeEmbeddingProvider
from jobradar.embeddings.gemini import GeminiEmbeddingProvider

__all__ = [
    "EmbeddingError",
    "EmbeddingProvider",
    "FakeEmbeddingProvider",
    "GeminiEmbeddingProvider",
    "create_embedding_provider",
    "l2_normalize",
]
