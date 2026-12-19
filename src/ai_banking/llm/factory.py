"""Builds providers from settings. The model and provider are configuration, not code (FR-13)."""

from ai_banking.config import Provider, Settings
from ai_banking.llm.base import ChatModel, Embedder
from ai_banking.llm.fake import FakeChat, FakeEmbedder, first_source_answer, lenient_judge
from ai_banking.llm.pricing import require_price


class ConfigError(ValueError):
    pass


def _key(settings: Settings, provider: Provider) -> str:
    secret = settings.openai_api_key if provider == "openai" else settings.anthropic_api_key
    if secret is None or not secret.get_secret_value():
        name = "OPENAI_API_KEY" if provider == "openai" else "ANTHROPIC_API_KEY"
        raise ConfigError(f"{name} is not set")
    return secret.get_secret_value()


def make_chat(settings: Settings, provider: Provider, model: str) -> ChatModel:
    require_price(model)
    if provider == "openai":
        from ai_banking.llm.providers import OpenAIChat

        return OpenAIChat(
            _key(settings, provider),
            model,
            reasoning_effort=settings.openai_reasoning_effort,
            max_tokens=settings.llm_max_output_tokens,
            timeout_s=settings.llm_timeout_s,
        )
    if provider == "anthropic":
        from ai_banking.llm.providers import AnthropicChat

        return AnthropicChat(
            _key(settings, provider),
            model,
            max_tokens=settings.llm_max_output_tokens,
            timeout_s=settings.llm_timeout_s,
        )
    if model == "fake-judge":
        return FakeChat(lenient_judge, model=model)
    if model == "fake-agent":
        from ai_banking.agent.fake import scripted_agent

        return FakeChat(scripted_agent, model=model)
    return FakeChat(first_source_answer, model=model)


def make_answer_model(settings: Settings) -> ChatModel:
    return make_chat(settings, settings.llm_provider, settings.llm_model)


def make_agent_model(settings: Settings) -> ChatModel:
    return make_chat(
        settings,
        settings.agent_provider or settings.llm_provider,
        settings.agent_model or settings.llm_model,
    )


def make_judge(settings: Settings) -> ChatModel:
    if (settings.judge_provider, settings.judge_model) == (
        settings.llm_provider,
        settings.llm_model,
    ):
        raise ConfigError("the judge must be a different model from the one that answers")
    return make_chat(settings, settings.judge_provider, settings.judge_model)


def make_embedder(settings: Settings) -> Embedder:
    if settings.embedding_provider == "fake":
        return FakeEmbedder(settings.embedding_dimensions)
    if settings.embedding_provider != "openai":
        raise ConfigError("embeddings are shared by both providers and come from OpenAI")
    require_price(settings.embedding_model)
    from ai_banking.llm.providers import OpenAIEmbedder

    return OpenAIEmbedder(
        _key(settings, "openai"),
        settings.embedding_model,
        settings.embedding_dimensions,
        settings.llm_timeout_s,
    )


__all__ = ["ConfigError", "FakeChat", "make_answer_model", "make_embedder", "make_judge"]
