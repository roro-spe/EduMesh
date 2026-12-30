"""Centralized application settings loaded from environment and .env.local."""

from functools import lru_cache
import os

from pydantic_settings import BaseSettings, SettingsConfigDict

env_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env.local")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=env_file,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── PostgreSQL ──
    db_host: str = "localhost"
    db_port: int = 5433          # PostgreSQL 默认映射端口
    db_name: str = "eduagent"
    db_user: str = ""
    db_password: str = ""

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def sync_database_url(self) -> str:
        return (
            f"postgresql://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    # ── Milvus ──
    milvus_host: str = "localhost"
    milvus_port: int = 19531     # Milvus 默认映射端口

    # ── LLM Providers ──
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model_chat: str = "deepseek-chat"
    deepseek_model_coder: str = "deepseek-coder"

    # Optional local Ollama fallback (OpenAI-compatible endpoint)
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3.5:0.8b"

    # ── Pluggable RAG Models (Full local weights vs Lite API/Ollama) ──
    embedding_provider: str = "local_bge"       # local_bge | ollama | openai_compatible
    embedding_model: str = "bge-m3"
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    reranker_enabled: bool = True

    reranker_model_path: str = "./models/reranker/bge-reranker-large"
    classifier_model_path: str = "./models/classifier/all-MiniLM-L6-v2"
    finetuned_classifier_path: str = "./models/classifier/query-classifier-finetuned"
    bge_m3_model_path: str = "./models/embedding/bge-m3"

    # ── LangGraph Checkpointer ──
    checkpointer_backend: str = "memory"        # memory | postgres

    # ── JWT ──
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 10080

    # ── MCP Servers ──
    kb_mcp_server_url: str = "http://localhost:8000/mcp/kb"
    web_search_mcp_url: str = "http://localhost:8000/mcp/web-search"

    # ── Web Search (Tavily optional, falls back to DuckDuckGo) ──
    tavily_api_key: str = ""

    # ── App Runtime ──
    app_env: str = "local"
    app_debug: bool = False
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    warmup_models: bool = True
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://cloud.langfuse.com"
    log_level: str = "INFO"
    default_tenant_id: str = "tenant_default"
    enable_demo_accounts: bool = True
    edumesh_demo_password: str = "Demo@123456"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
