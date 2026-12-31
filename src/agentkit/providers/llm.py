from collections.abc import Callable

from langchain_core.language_models import BaseChatModel

from ..settings import Settings
from .hardware import pick_local_model

Factory = Callable[[Settings, str], BaseChatModel]
PROVIDERS: dict[str, Factory] = {}


def provider(name: str):
    def register(fn: Factory) -> Factory:
        PROVIDERS[name] = fn
        return fn

    return register


def _key(value, name: str):
    if not value or not value.get_secret_value():
        raise ValueError(f"set {name}")
    return value


@provider("ollama")
def _ollama(s, model):
    from langchain_ollama import ChatOllama

    return ChatOllama(model=model, base_url=s.ollama_base_url, reasoning=s.llm_reasoning)


@provider("gemini")
def _gemini(s, model):
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(model=model, api_key=_key(s.gemini_api_key, "GEMINI_API_KEY"))


@provider("anthropic")
def _anthropic(s, model):
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(model=model, api_key=_key(s.anthropic_api_key, "ANTHROPIC_API_KEY"))


def _openai_compatible(key_field: str, base_url: str | None) -> Factory:
    def build(s, model):
        from langchain_openai import ChatOpenAI

        key = _key(getattr(s, key_field), key_field.upper())
        return ChatOpenAI(model=model, api_key=key, base_url=base_url)

    return build


PROVIDERS["openai"] = _openai_compatible("openai_api_key", None)
PROVIDERS["deepseek"] = _openai_compatible("deepseek_api_key", "https://api.deepseek.com/v1")
# OpenCode Zen: only its chat-completions models work through this adapter.
PROVIDERS["opencode"] = _openai_compatible("opencode_api_key", "https://opencode.ai/zen/v1")


def chat_model(s: Settings) -> BaseChatModel:
    if s.llm_provider not in PROVIDERS:
        raise ValueError(f"unknown LLM_PROVIDER {s.llm_provider!r}; choose from {sorted(PROVIDERS)}")
    model = s.llm_model
    if not model:
        if s.llm_provider != "ollama":
            raise ValueError("set LLM_MODEL for cloud providers")
        model = pick_local_model()
    return PROVIDERS[s.llm_provider](s, model)
