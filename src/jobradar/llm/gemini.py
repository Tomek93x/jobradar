import asyncio
import json
from typing import Any

import httpx
from pydantic import ValidationError

from jobradar.llm.base import AssessmentResult, LLMError, MatchAssessment
from jobradar.llm.prompt import RESPONSE_SCHEMA, SYSTEM_INSTRUCTION, build_user_prompt

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiMatchScorer:
    """Gemini `generateContent` with a JSON response schema (REST, no SDK).

    Transient failures (429, 5xx, network) are retried a few times with backoff, because this
    runs inside an API request; Flash models regularly answer 503 under load.
    """

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gemini-2.5-flash",
        thinking_budget: int | None = 0,
        max_attempts: int = 3,
        backoff_seconds: float = 1.0,
        client: httpx.AsyncClient | None = None,
        timeout: float = 45.0,
    ) -> None:
        if not api_key:
            raise ValueError("Gemini API key is empty")
        self._model = model
        self._thinking_budget = thinking_budget
        self._max_attempts = max_attempts
        self._backoff_seconds = backoff_seconds
        self._client = client or httpx.AsyncClient(base_url=GEMINI_API_BASE, timeout=timeout)
        self._headers = {"x-goog-api-key": api_key}

    @property
    def model(self) -> str:
        return self._model

    def _request_body(self, cv_text: str, offer_text: str) -> dict[str, Any]:
        generation_config: dict[str, Any] = {
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
            "temperature": 0.2,
        }
        if self._thinking_budget is not None:
            # 0 disables "thinking": measured ~1.5 s per call instead of ~8 s, same quality here.
            generation_config["thinkingConfig"] = {"thinkingBudget": self._thinking_budget}
        return {
            "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
            "contents": [
                {"role": "user", "parts": [{"text": build_user_prompt(cv_text, offer_text)}]}
            ],
            "generationConfig": generation_config,
        }

    async def _call(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._client.post(
                f"/models/{self._model}:generateContent", json=body, headers=self._headers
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
            data: dict[str, Any] = response.json()
        except ValueError as exc:
            raise LLMError("Gemini returned invalid JSON") from exc
        return data

    @staticmethod
    def _parse(data: dict[str, Any], fallback_model: str) -> AssessmentResult:
        try:
            candidate = data["candidates"][0]
            if candidate.get("finishReason") not in (None, "STOP"):
                raise LLMError(f"Gemini stopped with finishReason={candidate.get('finishReason')}")
            text = "".join(part.get("text", "") for part in candidate["content"]["parts"])
            assessment = MatchAssessment.model_validate(json.loads(text))
        except LLMError:
            raise
        except (KeyError, IndexError, TypeError, ValueError, ValidationError) as exc:
            raise LLMError(f"Unexpected Gemini response: {exc!r}") from exc
        usage = data.get("usageMetadata", {})
        return AssessmentResult(
            assessment=assessment,
            model_version=data.get("modelVersion") or fallback_model,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
        )

    async def assess(self, cv_text: str, offer_text: str) -> AssessmentResult:
        body = self._request_body(cv_text, offer_text)
        for attempt in range(1, self._max_attempts + 1):
            try:
                return self._parse(await self._call(body), self._model)
            except LLMError as exc:
                if not exc.retryable or attempt == self._max_attempts:
                    raise
                await asyncio.sleep(self._backoff_seconds * 2 ** (attempt - 1))
        raise AssertionError("unreachable")

    async def aclose(self) -> None:
        await self._client.aclose()
