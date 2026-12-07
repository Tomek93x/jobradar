from jobradar.config import Settings
from jobradar.embeddings.base import EmbeddingProvider
from jobradar.embeddings.fake import FakeEmbeddingProvider
from jobradar.embeddings.gemini import GeminiEmbeddingProvider


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_provider == "fake":
        return FakeEmbeddingProvider()
    if settings.gemini_api_key is None:
        raise ValueError(
            "JOBRADAR_GEMINI_API_KEY must be set when JOBRADAR_EMBEDDING_PROVIDER=gemini"
        )
    return GeminiEmbeddingProvider(
        settings.gemini_api_key.get_secret_value(),
        model=settings.gemini_embedding_model,
    )
