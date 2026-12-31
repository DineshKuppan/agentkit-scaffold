from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

Route = Literal["direct", "rag", "tool", "agent"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_provider: str = "ollama"
    llm_model: str = ""
    llm_reasoning: bool = False
    ollama_base_url: str = "http://localhost:11434"
    gemini_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    deepseek_api_key: SecretStr | None = None
    opencode_api_key: SecretStr | None = None

    embed_model: str = "nomic-embed-text"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "docs"
    database_url: str = "postgresql+asyncpg://app:app@localhost:5432/app"
    mcp_url: str = "http://localhost:6000/mcp"
    temporal_address: str = "localhost:7233"
    phoenix_endpoint: str = ""

    chunker: Literal["auto", "sentence", "markdown", "code"] = "auto"
    max_iterations: int = 7
    route_mode: Literal["auto"] | Route = "auto"
    rate_limit_per_minute: int = 30


@lru_cache
def settings() -> Settings:
    return Settings()
