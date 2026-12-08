"""Gemini `generateContent` returning JSON that follows a response schema (REST, no SDK).

Shared by the features added after the match scorer (technology normalisation, interview
questions): retries on transient errors, parses the JSON text, reports token usage.
"""

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import httpx

from jobradar.llm.base import LLMError
from jobradar.llm.gemini import GEMINI_API_BASE


@dataclass(frozen=True)
class JsonResult:
    data: Any
    model_version: str
    input_tokens: int | None
    output_tokens: int | None


class GeminiJsonClient:
    def __init__(
        self,
        api_key: str,
        *,
        model: str,
        thinking_budget: int | None = 0,
        max_attempts: int = 3,
        backoff_seconds: float = 1.0,
        client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("Gemini API key is empty")
        self.model = model
        self._thinking_budget = thinking_budget
        self._max_attempts = max_attempts
        self._backoff_seconds = backoff_seconds
        self._client = client or httpx.AsyncClient(base_url=GEMINI_API_BASE, timeout=timeout)
        self._headers = {"x-goog-api-key": api_key}

    def _body(
        self, system: str, prompt: str, schema: dict[str, Any], temperature: float
    ) -> dict[str, Any]:
        config: dict[str, Any] = {
            "responseMimeType": "application/json",
            "responseSchema": schema,
            "temperature": temperature,
        }
        if self._thinking_budget is not None:
            config["thinkingConfig"] = {"thinkingBudget": self._thinking_budget}
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": config,
        }

    async def _once(self, body: dict[str, Any]) -> JsonResult:
        try:
            response = await self._client.post(
                f"/models/{self.model}:generateContent", json=body, headers=self._headers
            )
        except httpx.HTTPError as exc:
            raise LLMError(f"Gemini request failed: {exc!r}", retryable=True) from exc
        if response.status_code != 200:
            retryable = response.status_code == 429 or response.status_code >= 500
            raise LLMError(
                f"Gemini returned HTTP {response.status_code}: {response.text[:300]}",
                retryable=retryable,
            )
        try:
            data = response.json()
            candidate = data["candidates"][0]
            if candidate.get("finishReason") not in (None, "STOP"):
                raise LLMError(f"Gemini stopped with finishReason={candidate.get('finishReason')}")
            text = "".join(part.get("text", "") for part in candidate["content"]["parts"])
            parsed = json.loads(text)
        except LLMError:
            raise
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError(f"Unexpected Gemini response: {exc!r}") from exc
        usage = data.get("usageMetadata", {})
        return JsonResult(
            data=parsed,
            model_version=data.get("modelVersion") or self.model,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
        )

    async def generate(
        self, system: str, prompt: str, schema: dict[str, Any], *, temperature: float = 0.2
    ) -> JsonResult:
        body = self._body(system, prompt, schema, temperature)
        for attempt in range(1, self._max_attempts + 1):
            try:
                return await self._once(body)
            except LLMError as exc:
                if not exc.retryable or attempt == self._max_attempts:
                    raise
                await asyncio.sleep(self._backoff_seconds * 2 ** (attempt - 1))
        raise AssertionError("unreachable")

    async def aclose(self) -> None:
        await self._client.aclose()
