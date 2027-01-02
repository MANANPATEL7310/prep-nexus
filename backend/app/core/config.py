"""Application settings loaded and validated from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Typed backend configuration (never logs or hardcodes real credentials)."""

    model_config = SettingsConfigDict(
        env_file=str(_BACKEND_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "PrepNexus API"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"

    # Database & Supabase Auth (Phase 3)
    database_url: str = Field(default="")
    supabase_url: str = Field(default="")
    supabase_jwt_audience: str = "authenticated"
    jwks_cache_ttl_seconds: int = 3600

    # CORS origins allowed to call FastAPI from the browser (comma-separated)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Cloudflare R2 (Phase 4)
    r2_endpoint: str = ""
    r2_bucket: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_region: str = "auto"
    r2_presign_ttl_seconds: int = 900
    max_upload_file_bytes: int = 25 * 1024 * 1024          # 25 MiB default per file
    r2_storage_warn_bytes: int = 8 * 1024 * 1024 * 1024    # 8 GiB warning threshold
    r2_storage_limit_bytes: int = 9 * 1024 * 1024 * 1024   # 9 GiB hard upload stop

    # Modal endpoints (Phase 5)
    modal_embed_url: str = ""
    modal_multimodal_url: str = ""
    modal_text_url: str = ""    # Optional override if text is ever split out
    modal_vision_url: str = ""  # Optional override if vision is ever split out
    modal_multimodal_model: str = "qwen3.5-9b"
    modal_key: str = ""
    modal_secret: str = ""
    modal_embedding_batch_size: int = 8
    modal_multimodal_concurrency: int = 8
    modal_max_retries: int = 2
    modal_embed_timeout_seconds: float = 180.0
    modal_multimodal_timeout_seconds: float = 600.0

    # Optional Groq hosted inference API (lightweight chat / classification)
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model_fast: str = "openai/gpt-oss-20b"
    groq_model_reasoning: str = "openai/gpt-oss-120b"
    groq_timeout_seconds: float = 60.0

    # Optional Google Gemini API (fast secondary chat fallback: Groq -> Gemini -> Modal Qwen3.5-9B)
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: float = 60.0

    # Cited study-assistant chatbot (Phase 12)
    chat_max_history_turns: int = 6

    # Document ingestion & background jobs (Phase 6)
    ingestion_run_vision: bool = False
    ingestion_max_vision_figures: int = 15
    ingestion_max_attempts: int = 3
    ingestion_stale_seconds: int = 600

    # Knowledge & topic coverage (Phase 8)
    coverage_min_words: int = 60
    topic_norm_use_llm: bool = False

    # Study guide generation (Phase 10)
    # 'strict' (default) grounds strictly in uploaded material; 'supplemented' reserved for future external sources.
    generation_grounding_mode: str = "strict"
    generation_max_sections: int = 60
    generation_max_tokens_per_guide: int = 120000

    @property
    def resolved_modal_text_url(self) -> str:
        return (self.modal_text_url or self.modal_multimodal_url).strip().rstrip("/")

    @property
    def resolved_modal_vision_url(self) -> str:
        return (self.modal_vision_url or self.modal_multimodal_url).strip().rstrip("/")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def supabase_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def supabase_jwks_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"

    @property
    def sqlalchemy_database_url(self) -> str:
        """Normalize standard postgresql:// URIs to SQLAlchemy + psycopg v3 driver."""
        url = self.database_url.strip()
        if not url:
            return ""
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
