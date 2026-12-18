"""The real providers. SDKs are imported lazily so tests run without network or keys."""

import time
from typing import Any

from ai_banking.llm.base import Completion, Embedding, LLMError


class OpenAIChat:
    provider = "openai"

    def __init__(
        self, api_key: str, model: str, *, reasoning_effort: str, max_tokens: int, timeout_s: float
    ) -> None:
        from openai import OpenAI

        self.model = model
        # Typed as Any: the SDK's overloads list model names, and ours come from settings.
        self._client: Any = OpenAI(api_key=api_key, timeout=timeout_s, max_retries=2)
        self._effort = reasoning_effort
        self._max_tokens = max_tokens

    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int | None = None,
        schema: dict[str, Any] | None = None,
    ) -> Completion:
        started = time.perf_counter()
        try:
            extra: dict[str, Any] = {}
            if schema is not None:
                extra["text"] = {
                    "format": {
                        "type": "json_schema",
                        "name": "reply",
                        "schema": schema,
                        "strict": True,
                    }
                }
            response = self._client.responses.create(
                model=self.model,
                instructions=system,
                input=user,
                reasoning={"effort": self._effort},
                # Reasoning tokens count as output, so leave room for them.
                max_output_tokens=(max_tokens or self._max_tokens) * 4,
                **extra,
            )
        except Exception as exc:  # the SDK raises many types; callers need one
            raise LLMError(f"OpenAI call failed: {type(exc).__name__}: {exc}") from exc
        usage = response.usage
        return Completion(
            text=response.output_text,
            provider=self.provider,
            model=self.model,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )


class AnthropicChat:
    provider = "anthropic"

    def __init__(self, api_key: str, model: str, *, max_tokens: int, timeout_s: float) -> None:
        from anthropic import Anthropic

        self.model = model
        self._client = Anthropic(api_key=api_key, timeout=timeout_s, max_retries=2)
        self._max_tokens = max_tokens

    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int | None = None,
        schema: dict[str, Any] | None = None,
    ) -> Completion:
        started = time.perf_counter()
        try:
            extra: dict[str, Any] = {}
            if schema is not None:
                extra["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
            response = self._client.messages.create(
                model=self.model,
                max_tokens=max_tokens or self._max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                **extra,
            )
        except Exception as exc:
            raise LLMError(f"Anthropic call failed: {type(exc).__name__}: {exc}") from exc
        text = "".join(getattr(block, "text", "") for block in response.content)
        return Completion(
            text=text,
            provider=self.provider,
            model=self.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )


class OpenAIEmbedder:
    provider = "openai"

    def __init__(self, api_key: str, model: str, dimensions: int, timeout_s: float) -> None:
        from openai import OpenAI

        self.model = model
        self.dimensions = dimensions
        self._client = OpenAI(api_key=api_key, timeout=timeout_s, max_retries=2)

    def embed(self, texts: list[str]) -> Embedding:
        started = time.perf_counter()
        vectors: list[list[float]] = []
        tokens = 0
        try:
            for i in range(0, len(texts), 256):  # stay well under the per-request input limit
                response: Any = self._client.embeddings.create(
                    model=self.model, input=texts[i : i + 256], dimensions=self.dimensions
                )
                vectors.extend(item.embedding for item in response.data)
                tokens += response.usage.prompt_tokens
        except Exception as exc:
            raise LLMError(f"OpenAI embeddings failed: {type(exc).__name__}: {exc}") from exc
        return Embedding(
            vectors=vectors,
            provider=self.provider,
            model=self.model,
            input_tokens=tokens,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )
