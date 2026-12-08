"""LLM fallback for offer tags the dictionary does not know (results cached in tech_aliases)."""

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from jobradar.config import Settings
from jobradar.llm.gemini_json import GeminiJsonClient

SYSTEM = (
    "You normalise technology tags from IT job offers. For each raw tag return the canonical "
    "name of the technology, tool, framework, language, database, cloud service or platform it "
    "refers to, with its official spelling (e.g. 'postgres 15' -> 'PostgreSQL', 'k8s' -> "
    "'Kubernetes', 'reactjs' -> 'React'). Return null when the tag is not a technology: spoken "
    "languages, soft skills, methodologies, contract types, seniority, job areas or anything "
    "unclear. Keep the order and return exactly one item per raw tag."
)
SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "raw": {"type": "STRING"},
                    "canonical": {"type": "STRING", "nullable": True},
                },
                "required": ["raw", "canonical"],
            },
        }
    },
    "required": ["items"],
}
MAX_CANONICAL_CHARS = 60


@dataclass
class NormalizedTags:
    mapping: dict[str, str | None] = field(default_factory=dict)  # raw (as given) -> canonical
    input_tokens: int | None = None
    output_tokens: int | None = None


class TagNormalizer(Protocol):
    @property
    def model(self) -> str: ...

    async def normalize(self, tags: list[str]) -> NormalizedTags: ...

    async def aclose(self) -> None: ...


_LOOKS_TECHNICAL = re.compile(r"^[A-Za-z][\w.+#/-]*(?: [\w.+#/-]+)?$")


class FakeTagNormalizer:
    """Offline stand-in: one- or two-word tags are technologies, longer phrases are not."""

    model = "fake-normalizer"

    async def normalize(self, tags: list[str]) -> NormalizedTags:
        return NormalizedTags(
            {t: t.strip() if _LOOKS_TECHNICAL.match(t.strip()) else None for t in tags}
        )

    async def aclose(self) -> None:
        return None


class GeminiTagNormalizer:
    def __init__(self, client: GeminiJsonClient) -> None:
        self._client = client

    @property
    def model(self) -> str:
        return self._client.model

    async def normalize(self, tags: list[str]) -> NormalizedTags:
        prompt = "Raw tags (JSON array):\n" + "\n".join(f"- {t}" for t in tags)
        result = await self._client.generate(SYSTEM, prompt, SCHEMA, temperature=0.0)
        mapping: dict[str, str | None] = {}
        items = result.data.get("items", []) if isinstance(result.data, dict) else []
        by_raw = {str(i.get("raw", "")).strip().lower(): i.get("canonical") for i in items}
        for tag in tags:
            value = by_raw.get(tag.strip().lower())
            canonical = str(value).strip() if value else None
            mapping[tag] = canonical[:MAX_CANONICAL_CHARS] if canonical else None
        return NormalizedTags(mapping, result.input_tokens, result.output_tokens)

    async def aclose(self) -> None:
        await self._client.aclose()


def create_tag_normalizer(settings: Settings) -> TagNormalizer:
    if settings.llm_provider == "fake":
        return FakeTagNormalizer()
    if settings.gemini_api_key is None:
        raise ValueError("JOBRADAR_GEMINI_API_KEY must be set when JOBRADAR_LLM_PROVIDER=gemini")
    return GeminiTagNormalizer(
        GeminiJsonClient(
            settings.gemini_api_key.get_secret_value(),
            model=settings.gemini_llm_model,
            thinking_budget=settings.gemini_llm_thinking_budget,
        )
    )
