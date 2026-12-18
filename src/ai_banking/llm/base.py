"""What the rest of the code sees of a model: text in, text out, tokens counted."""

from dataclasses import dataclass
from typing import Protocol


class LLMError(RuntimeError):
    """A provider failed or answered in a way we cannot use."""


@dataclass(frozen=True)
class Completion:
    text: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int


@dataclass(frozen=True)
class Embedding:
    vectors: list[list[float]]
    provider: str
    model: str
    input_tokens: int
    latency_ms: int


class ChatModel(Protocol):
    provider: str
    model: str

    def complete(self, system: str, user: str, *, max_tokens: int | None = None) -> Completion: ...


class Embedder(Protocol):
    provider: str
    model: str
    dimensions: int

    def embed(self, texts: list[str]) -> Embedding: ...
