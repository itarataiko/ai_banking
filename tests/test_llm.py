from decimal import Decimal

import pytest
from pydantic import SecretStr

from ai_banking.config import Settings
from ai_banking.llm.factory import ConfigError, make_answer_model, make_embedder, make_judge
from ai_banking.llm.fake import FakeChat, FakeEmbedder
from ai_banking.llm.metered import MemoryRecorder, MeteredChat, MeteredEmbedder
from ai_banking.llm.pricing import UnknownModelError, cost_usd


def test_cost_is_per_million_tokens() -> None:
    assert cost_usd("claude-haiku-5-5", 1_000_000, 0) == Decimal("0.10")
    assert cost_usd("gpt-6-luna", 2000, 1000) == Decimal("0.0007")


def test_a_model_without_a_price_cannot_be_used() -> None:
    with pytest.raises(UnknownModelError):
        MeteredChat(FakeChat(lambda s, u: "", model="mystery-model"), MemoryRecorder(), "u", "p")


def test_every_call_is_recorded_with_user_and_purpose() -> None:
    record = MemoryRecorder()
    chat = MeteredChat(FakeChat(lambda s, u: "hello there"), record, "alice", "rag_answer")
    chat.complete("system", "one two three")
    embedder = MeteredEmbedder(FakeEmbedder(8), record, "alice", "rag_search")
    embedder.embed(["four five"])
    assert [(c.user_id, c.purpose) for c in record.calls] == [
        ("alice", "rag_answer"),
        ("alice", "rag_search"),
    ]
    assert record.calls[0].input_tokens == 4 and record.calls[0].output_tokens == 2


def test_missing_keys_and_a_self_judging_model_are_config_errors() -> None:
    settings = Settings(_env_file=None, openai_api_key=None, anthropic_api_key=None)  # type: ignore[call-arg]
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY"):
        make_answer_model(settings)
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        make_embedder(settings)
    same = Settings(  # type: ignore[call-arg]
        _env_file=None,
        llm_provider="openai",
        llm_model="gpt-6-luna",
        judge_provider="openai",
        judge_model="gpt-6-luna",
        openai_api_key=SecretStr("x"),
    )
    with pytest.raises(ConfigError, match="different model"):
        make_judge(same)


def test_real_providers_build_with_keys_and_no_network() -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, openai_api_key=SecretStr("x"), anthropic_api_key=SecretStr("y")
    )
    assert make_answer_model(settings).model == "claude-haiku-5-5"
    assert make_embedder(settings).dimensions == 1536
    assert make_judge(settings).model == "gpt-6.1-terra"


def test_fake_embeddings_measure_word_overlap() -> None:
    e = FakeEmbedder(256)
    a, b, c = e.embed(
        ["cash desk withdrawal", "withdrawal at the cash desk", "card scheme"]
    ).vectors

    def cos(x: list[float], y: list[float]) -> float:
        return sum(i * j for i, j in zip(x, y, strict=True))

    assert cos(a, b) > 0.9 > cos(a, c)


class _Endpoint:
    def __init__(self, response: object) -> None:
        self.response = response
        self.kwargs: dict[str, object] = {}

    def create(self, **kwargs: object) -> object:
        self.kwargs = kwargs
        return self.response


SCHEMA = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}


def test_openai_gets_the_schema_as_strict_structured_output() -> None:
    from types import SimpleNamespace

    from ai_banking.llm.providers import OpenAIChat

    chat = OpenAIChat("x", "gpt-6-luna", reasoning_effort="low", max_tokens=100, timeout_s=1)
    usage = SimpleNamespace(input_tokens=11, output_tokens=7)
    endpoint = _Endpoint(SimpleNamespace(output_text='{"a": 1}', usage=usage))
    chat._client = SimpleNamespace(responses=endpoint)
    result = chat.complete("sys", "user", schema=SCHEMA)
    assert endpoint.kwargs["text"] == {
        "format": {"type": "json_schema", "name": "reply", "schema": SCHEMA, "strict": True}
    }
    assert endpoint.kwargs["instructions"] == "sys" and endpoint.kwargs["input"] == "user"
    assert (result.text, result.input_tokens, result.output_tokens) == ('{"a": 1}', 11, 7)
    chat.complete("sys", "user")
    assert "text" not in endpoint.kwargs


def test_anthropic_gets_the_schema_in_output_config() -> None:
    from types import SimpleNamespace

    from ai_banking.llm.providers import AnthropicChat

    chat = AnthropicChat("x", "claude-haiku-5-5", max_tokens=100, timeout_s=1)
    response = SimpleNamespace(
        content=[SimpleNamespace(text='{"a": 1}')],
        usage=SimpleNamespace(input_tokens=5, output_tokens=3),
    )
    endpoint = _Endpoint(response)
    chat._client = SimpleNamespace(messages=endpoint)
    result = chat.complete("sys", "user", schema=SCHEMA)
    assert endpoint.kwargs["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}}
    assert endpoint.kwargs["system"] == "sys"
    assert result.text == '{"a": 1}' and result.input_tokens == 5
