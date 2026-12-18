"""One question, end to end: mask, search, rerank, answer, check, restore, meter."""

import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import psycopg

from ai_banking.llm.base import ChatModel, Completion, Embedder, Embedding
from ai_banking.llm.metered import MeteredChat, MeteredEmbedder, Recorder
from ai_banking.llm.pricing import cost_usd
from ai_banking.privacy import mask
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


@dataclass
class RagService:
    database_url: str
    embedder: Embedder
    chat: ChatModel
    record: Recorder
    reranker: ChatModel | None = None
    candidates: int = 20
    top_k: int = 5

    def retrieve(
        self, question: str, as_of: date, user_id: str
    ) -> tuple[list[Hit], list[Hit], list[Completion], int]:
        """Hybrid search, then rerank: candidates, sources, completions, embedding tokens."""
        embedder = _CountingEmbedder(
            MeteredEmbedder(self.embedder, self.record, user_id, "rag_search")
        )
        with psycopg.connect(self.database_url) as conn:
            candidates = search(conn, embedder, question, as_of, candidates=self.candidates)
        completions: list[Completion] = []
        if self.reranker is not None and len(candidates) > self.top_k:
            reranker = MeteredChat(self.reranker, self.record, user_id, "rag_rerank")
            sources, done = rerank(reranker, question, candidates, self.top_k)
            completions.append(done)
        else:
            sources = candidates[: self.top_k]
        return candidates, sources, completions, embedder.tokens

    def ask(
        self, question: str, as_of: date, user_id: str, *, use_sources: bool = True
    ) -> AskResult:
        started = time.perf_counter()
        masked = mask(question)
        chat = MeteredChat(self.chat, self.record, user_id, "rag_answer")
        completions: list[Completion] = []
        candidates: list[Hit] = []
        sources: list[Hit] = []
        embed_tokens = 0
        cost = Decimal(0)

        if use_sources:
            candidates, sources, completions, embed_tokens = self.retrieve(
                masked.text, as_of, user_id
            )
            cost += cost_usd(self.embedder.model, embed_tokens, 0)
            draft, done = answer(chat, masked.text, as_of, sources)
        else:
            draft, done = answer_without_sources(chat, masked.text, as_of)
        completions.append(done)
        cost += sum(
            (cost_usd(c.model, c.input_tokens, c.output_tokens) for c in completions), Decimal(0)
        )
        restored = Draft(
            masked.restore(draft.text),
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
            masked_labels=len(masked.labels),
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
