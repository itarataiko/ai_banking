"""Metering: every call is written to model_calls with its user, request, purpose, tokens and
cost.

`MeteredChat` and `MeteredEmbedder` wrap a provider; nothing else in the code calls a provider
directly. They are also the last guard for personal data: a request in which an IBAN, phone or tax
number is still unmasked is not sent (PersonalDataBlocked). The recorder is a callable so tests
can collect calls in memory.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import psycopg

from ai_banking.llm.base import ChatModel, Completion, Embedder, Embedding
from ai_banking.llm.pricing import cost_usd, require_price
from ai_banking.privacy import PersonalDataBlocked, contains_personal_data


@dataclass(frozen=True)
class CallRecord:
    user_id: str
    purpose: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    latency_ms: int
    request_id: str | None = None


Recorder = Callable[[CallRecord], None]


def db_recorder(database_url: str) -> Recorder:
    def record(call: CallRecord) -> None:
        with psycopg.connect(database_url) as conn:
            conn.execute(
                "INSERT INTO model_calls (user_id, purpose, provider, model, input_tokens,"
                " output_tokens, cost_usd, latency_ms, request_id)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    call.user_id,
                    call.purpose,
                    call.provider,
                    call.model,
                    call.input_tokens,
                    call.output_tokens,
                    call.cost_usd,
                    call.latency_ms,
                    call.request_id,
                ),
            )

    return record


def guard(*texts: str) -> None:
    if any(contains_personal_data(t) for t in texts):
        raise PersonalDataBlocked("a model request still held personal data; nothing was sent")


class MemoryRecorder:
    def __init__(self) -> None:
        self.calls: list[CallRecord] = []

    def __call__(self, call: CallRecord) -> None:
        self.calls.append(call)


class MeteredChat:
    def __init__(
        self,
        inner: ChatModel,
        record: Recorder,
        user_id: str,
        purpose: str,
        request_id: str | None = None,
    ) -> None:
        require_price(inner.model)
        self.inner = inner
        self.provider = inner.provider
        self.model = inner.model
        self._record = record
        self.user_id = user_id
        self.purpose = purpose
        self.request_id = request_id

    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int | None = None,
        schema: dict[str, Any] | None = None,
    ) -> Completion:
        guard(system, user)
        result = self.inner.complete(system, user, max_tokens=max_tokens, schema=schema)
        self._record(
            CallRecord(
                user_id=self.user_id,
                purpose=self.purpose,
                provider=result.provider,
                model=result.model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_usd=cost_usd(result.model, result.input_tokens, result.output_tokens),
                latency_ms=result.latency_ms,
                request_id=self.request_id,
            )
        )
        return result


class MeteredEmbedder:
    def __init__(
        self,
        inner: Embedder,
        record: Recorder,
        user_id: str,
        purpose: str,
        request_id: str | None = None,
    ) -> None:
        require_price(inner.model)
        self.inner = inner
        self.provider = inner.provider
        self.model = inner.model
        self.dimensions = inner.dimensions
        self._record = record
        self.user_id = user_id
        self.purpose = purpose
        self.request_id = request_id

    def embed(self, texts: list[str]) -> Embedding:
        guard(*texts)
        result = self.inner.embed(texts)
        self._record(
            CallRecord(
                user_id=self.user_id,
                purpose=self.purpose,
                provider=result.provider,
                model=result.model,
                input_tokens=result.input_tokens,
                output_tokens=0,
                cost_usd=cost_usd(result.model, result.input_tokens, 0),
                latency_ms=result.latency_ms,
                request_id=self.request_id,
            )
        )
        return result
