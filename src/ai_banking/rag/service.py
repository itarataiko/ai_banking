"""One question, end to end: mask, search, rerank, answer, check, show, meter."""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

import psycopg

from ai_banking.llm.base import ChatModel, Completion, Embedder, Embedding
from ai_banking.llm.metered import MeteredChat, MeteredEmbedder, Recorder
from ai_banking.llm.pricing import cost_usd
from ai_banking.privacy import Masker
from ai_banking.rag.answer import Draft, answer, answer_without_sources, rerank
from ai_banking.rag.retrieve import Hit, search


@dataclass(frozen=True)
class AskResult:
    draft: Draft
    candidates: list[Hit]  # fused hybrid order, before reranking
    sources: list[Hit]  # what the model saw
    completions: list[Completion]
    embedding_tokens: int
    cost_usd: Decimal
    latency_ms: int
    masked_labels: int
    masked_question: str = ""  # what the model saw, for the audit journal


@dataclass
class RagService:
    database_url: str
    embedder: Embedder
    chat: ChatModel
    record: Recorder
    reranker: ChatModel | None = None
    candidates: int = 20
    top_k: int = 5
    # Customer and employee names, masked in questions like IBANs and tax numbers.
    names: Callable[[], Sequence[str]] = field(default=lambda: ())

    def retrieve(
        self, question: str, as_of: date, user_id: str, request_id: str | None = None
    ) -> tuple[list[Hit], list[Hit], list[Completion], int]:
        """Hybrid search, then rerank: candidates, sources, completions, embedding tokens."""
        embedder = _CountingEmbedder(
            MeteredEmbedder(self.embedder, self.record, user_id, "rag_search", request_id)
        )
        with psycopg.connect(self.database_url) as conn:
            candidates = search(conn, embedder, question, as_of, candidates=self.candidates)
        completions: list[Completion] = []
        if self.reranker is not None and len(candidates) > self.top_k:
            reranker = MeteredChat(self.reranker, self.record, user_id, "rag_rerank", request_id)
            sources, done = rerank(reranker, question, candidates, self.top_k)
            completions.append(done)
        else:
            sources = candidates[: self.top_k]
        return candidates, sources, completions, embedder.tokens

    def ask(
        self,
        question: str,
        as_of: date,
        user_id: str,
        *,
        use_sources: bool = True,
        request_id: str | None = None,
    ) -> AskResult:
        started = time.perf_counter()
        masker = Masker(self.names())
        masked_question = masker.text(question)
        chat = MeteredChat(self.chat, self.record, user_id, "rag_answer", request_id)
        completions: list[Completion] = []
        candidates: list[Hit] = []
        sources: list[Hit] = []
        embed_tokens = 0
        cost = Decimal(0)

        if use_sources:
            candidates, sources, completions, embed_tokens = self.retrieve(
                masked_question, as_of, user_id, request_id
            )
            cost += cost_usd(self.embedder.model, embed_tokens, 0)
            draft, done = answer(chat, masked_question, as_of, sources)
        else:
            draft, done = answer_without_sources(chat, masked_question, as_of)
        completions.append(done)
        cost += sum(
            (cost_usd(c.model, c.input_tokens, c.output_tokens) for c in completions), Decimal(0)
        )
        # Names come back in full; IBANs, tax numbers and phones only as their last four
        # characters (POL-026, 3.2).
        restored = Draft(
            masker.display(draft.text),
            draft.citations,
            draft.refused,
            draft.override,
            draft.invalid_citations,
        )
        return AskResult(
            draft=restored,
            candidates=candidates,
            sources=sources,
            completions=completions,
            embedding_tokens=embed_tokens,
            cost_usd=cost,
            latency_ms=round((time.perf_counter() - started) * 1000),
            masked_labels=len(masker.labels),
            masked_question=masked_question,
        )


class _CountingEmbedder:
    def __init__(self, inner: MeteredEmbedder) -> None:
        self.inner = inner
        self.provider = inner.provider
        self.model = inner.model
        self.dimensions = inner.dimensions
        self.tokens = 0

    def embed(self, texts: list[str]) -> Embedding:
        result = self.inner.embed(texts)
        self.tokens += result.input_tokens
        return result
