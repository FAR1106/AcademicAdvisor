"""Central configuration, loaded from environment variables / .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    # Database
    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_user: str = "root"
    db_password: str = ""
    db_name: str = "academicadvisor"
    db_test_name: str = "academicadvisor_test"

    # Auth
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = False  # set true when served over HTTPS
    superadmin_email: str = ""
    superadmin_password: str = ""

    # Email: "outbox" writes messages to data/outbox (development); "smtp" sends them.
    email_mode: str = "outbox"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = "AcademicAdvisor <no-reply@localhost>"
    smtp_starttls: bool = True
    app_base_url: str = "http://localhost:5173"
    verification_code_minutes: int = 15
    password_reset_minutes: int = 30

    # Quick demo access (sign-in page buttons). Off unless explicitly enabled.
    demo_access_enabled: bool = False
    rate_limit_enabled: bool = True

    # Ollama
    ollama_base_url: str = "http://127.0.0.1:11434"
    base_model_name: str = "qwen3:4b"
    embedding_model_name: str = "nomic-embed-text"
    ollama_keep_alive: str = "2h"
    preload_models: bool = True  # load chat and embedding models when the backend starts
    hf_base_model: str = "Qwen/Qwen3-4B-Thinking-2507"

    # Generation
    llm_temperature: float = 0.6
    llm_repeat_penalty: float = 1.1
    max_generation_tokens: int = 1536
    context_length: int = 4096
    max_history_messages: int = 6
    inference_timeout_seconds: int = 300

    # Retrieval
    chroma_persist_dir: str = "data/chroma"
    retrieval_top_k: int = 4
    embedding_batch_size: int = 64

    # Uploads
    upload_dir: str = "data/uploads"
    max_upload_size_mb: int = 25

    # API
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"

    # Overridden by the test suite to point at the test database.
    db_name_override: str | None = Field(default=None, exclude=True)

    @property
    def active_db_name(self) -> str:
        return self.db_name_override or self.db_name

    def database_url(self, with_db: bool = True) -> str:
        auth = f"{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
        base = f"mysql+pymysql://{auth}@{self.db_host}:{self.db_port}"
        return f"{base}/{self.active_db_name}?charset=utf8mb4" if with_db else base

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def path(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else BASE_DIR / p

    @property
    def chroma_path(self) -> Path:
        return self.path(self.chroma_persist_dir)

    @property
    def upload_path(self) -> Path:
        return self.path(self.upload_dir)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


RESULTS_DIR = BASE_DIR / "results"
ADAPTER_DIR = BASE_DIR / "models" / "lora" / "adapters"
GGUF_DIR = BASE_DIR / "models" / "lora" / "gguf"
TRAINING_DATA_DIR = BASE_DIR / "data" / "processed" / "lora"

ARCHITECTURES = ("prompt_only", "rag", "lora", "hybrid")
ARCHITECTURE_LABELS = {
    "prompt_only": "Prompt-Only",
    "rag": "RAG",
    "lora": "PEFT-LoRA",
    "hybrid": "Hybrid",
}
