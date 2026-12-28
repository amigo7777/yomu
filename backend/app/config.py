import logging

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://reader:reader@db:5432/reader"
    redis_url: str = "redis://redis:6379/0"

    storage_backend: str = "local"  # local | s3
    storage_dir: str = "/data/books"
    s3_endpoint: str = "http://minio:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket: str = "books"

    jwt_secret: str = "change-me"
    jwt_days: int = 7

    translation_provider: str = "madlad"  # only registered local providers
    translation_fallback: str = ""  # reserved for a future approved local provider

    @field_validator("translation_provider", "translation_fallback", mode="before")
    @classmethod
    def normalize_provider(cls, value, info):
        if isinstance(value, str):
            value = value.strip().lower()
            if info.field_name == "translation_fallback" and value == "nllb":
                logging.getLogger(__name__).warning("TRANSLATION_FALLBACK=nllb is retired and ignored; set TRANSLATION_FALLBACK= in .env")
                return ""
        return value
    translation_context_enabled: bool = True
    translation_context_max_sentences: int = Field(default=4, ge=1)
    translation_context_max_tokens: int = Field(default=400, ge=1, le=400)
    translation_alignment_enabled: bool = False
    translation_alignment_model: str = "sentence-transformers/LaBSE"
    translation_alignment_batch_size: int = Field(default=8, ge=1, le=32)
    translation_alignment_max_chars: int = Field(default=1000, ge=1, le=3000)
    translation_alignment_local_files_only: bool = True
    madlad_model: str = "google/madlad400-3b-mt"
    madlad_quant: str = ""  # "" | 8bit | 4bit
    # Process-local queue; timeout bounds waiting, not an active generation.
    madlad_max_waiters: int = Field(default=4, ge=0, le=32)
    madlad_queue_timeout_seconds: float = Field(default=120, gt=0, le=600)
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"

    # обогащение словаря русскими значениями (scripts/enrich.py)
    enrich_provider: str = "claude"  # claude | openai (любой OpenAI-совместимый сервер, например локальная модель)
    enrich_model: str = ""  # пусто: для claude берётся anthropic_model
    enrich_base_url: str = "http://localhost:8000/v1"
    enrich_api_key: str = ""

    cors_origins: str = "http://localhost:8080,http://localhost:5173"
    max_upload_mb: int = 100


settings = Settings()
