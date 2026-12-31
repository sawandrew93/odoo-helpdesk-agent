# app/config.py
# Configuration management using Pydantic Settings v2
import os
import json
from functools import lru_cache
from pathlib import Path
from typing import Optional, List
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Load .env file
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _parse_list(v: str | List[str]) -> List[str]:
    """Parse comma-separated string to list."""
    if isinstance(v, list):
        return v
    if not v:
        return []
    return [item.strip() for item in v.split(",") if item.strip()]


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Environment ---
    environment: str = Field(default="local", validation_alias="ENVIRONMENT")
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")

    # --- Odoo ---
    odoo_url: str = Field(default="https://test.odoo.com", validation_alias="ODOO_URL")
    odoo_db: str = Field(default="test", validation_alias="ODOO_DB")
    odoo_api_key: str = Field(default="test_key", validation_alias="ODOO_API_KEY")
    odoo_api_user_login: Optional[str] = Field(default=None, validation_alias="ODOO_API_USER_LOGIN")
    odoo_timeout: int = Field(default=60, validation_alias="ODOO_TIMEOUT")

    # Polling settings
    polling_enabled: bool = Field(default=True, validation_alias="POLLING_ENABLED")
    polling_interval_seconds: int = Field(default=60, validation_alias="POLLING_INTERVAL_SECONDS")
    polling_batch_size: int = Field(default=50, validation_alias="POLLING_BATCH_SIZE")

    # --- Database ---
    database_url: str = Field(default="postgresql+psycopg2://postgres:postgres@localhost:5432/odoo_agent", validation_alias="DATABASE_URL")

    # --- Vector Backend ---
    vector_backend: str = Field(default="pgvector", validation_alias="VECTOR_BACKEND")
    qdrant_url: str = Field(default="http://localhost:6333", validation_alias="QDRANT_URL")
    qdrant_api_key: Optional[str] = Field(default=None, validation_alias="QDRANT_API_KEY")

    # --- Google Sheets ---
    google_sheets_url: str = Field(default="https://docs.google.com/spreadsheets/d/test/edit", validation_alias="GOOGLE_SHEETS_URL")
    google_service_account_key_path: Optional[str] = Field(default=None, validation_alias="GOOGLE_SERVICE_ACCOUNT_KEY_PATH")
    google_service_account_key_json: Optional[str] = Field(default=None, validation_alias="GOOGLE_SERVICE_ACCOUNT_KEY_JSON")

    # --- Embeddings & LLM (Ollama) ---
    ollama_host: str = Field(default="http://localhost:11434", validation_alias="OLLAMA_HOST")
    ollama_api_key: Optional[str] = Field(default=None, validation_alias="OLLAMA_API_KEY")

    # Different models for different tasks (quality vs speed tradeoff)
    kb_llm_model: str = Field(default="gpt-oss-20b", validation_alias="KB_LLM_MODEL")
    drift_llm_model: str = Field(default="gpt-oss-20b", validation_alias="DRIFT_LLM_MODEL")
    responder_model: str = Field(default="llama3.1:8b", validation_alias="RESPONDER_MODEL")

    embedding_model: str = Field(default="bge-m3:latest", validation_alias="EMBEDDING_MODEL")
    embedding_dim: int = Field(default=1024, validation_alias="EMBEDDING_DIM")

    # --- Agent Behavior ---
    agent_log_prefix: str = Field(default="[AI Agent] ", validation_alias="AGENT_LOG_PREFIX")
    default_assignee_team: str = Field(default="Helpdesk", validation_alias="DEFAULT_ASSIGNEE_TEAM")
    default_assignee_user: str = Field(default="helpdesk@company.com", validation_alias="DEFAULT_ASSIGNEE_USER")
    drift_check_hours: int = Field(default=24, validation_alias="DRIFT_CHECK_HOURS")
    top_k_matches: int = Field(default=3, validation_alias="TOP_K_MATCHES")
    similarity_threshold: float = Field(default=0.30, validation_alias="SIMILARITY_THRESHOLD")

    # --- Security ---
    api_keys_raw: str = Field(default="", validation_alias="API_KEYS")
    rate_limit_requests: int = Field(default=100, validation_alias="RATE_LIMIT_REQUESTS")
    rate_limit_window: int = Field(default=60, validation_alias="RATE_LIMIT_WINDOW")  # seconds

    # --- Huawei Cloud ---
    huawei_project_id: Optional[str] = Field(default=None, validation_alias="HUAWEI_PROJECT_ID")
    huawei_region: Optional[str] = Field(default=None, validation_alias="HUAWEI_REGION")

    functiongraph_app_name: Optional[str] = Field(default=None, validation_alias="FUNCTIONGRAPH_APP_NAME")

    @property
    def api_keys(self) -> List[str]:
        """Parse comma-separated API keys."""
        return _parse_list(self.api_keys_raw)

    # --- App ---
    app_host: str = Field(default="0.0.0.0", validation_alias="APP_HOST")
    app_port: int = Field(default=8000, validation_alias="APP_PORT")

    @property
    def is_local(self) -> bool:
        return self.environment == "local"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @field_validator("embedding_dim", mode="before")
    @classmethod
    def _default_embedding_dim(cls, v: Optional[int], info) -> int:
        """Auto-detect embedding dimension from model name if not explicitly set."""
        if v is not None and v > 0:
            return v
        # Get embedding_model from data if available
        model = getattr(info, "data", {}).get("embedding_model", "bge-m3:latest").lower()
        if "bge-m3" in model:
            return 1024
        if "nomic-embed-text" in model:
            return 768
        if "bge-large" in model or "bge-base" in model:
            return 1024
        if "text-embedding-3-large" in model:
            return 3072
        if "text-embedding-3-small" in model or "text-embedding-ada-002" in model:
            return 1536
        return 1024  # Default to bge-m3 dimension

    def get_google_credentials(self) -> dict:
        """Get Google credentials from file or JSON env var."""
        if self.google_service_account_key_json:
            return json.loads(self.google_service_account_key_json)
        if self.google_service_account_key_path:
            path = Path(self.google_service_account_key_path)
            if path.exists():
                return json.loads(path.read_text())
        raise ValueError("Google credentials not found. Set GOOGLE_SERVICE_ACCOUNT_KEY_PATH or GOOGLE_SERVICE_ACCOUNT_KEY_JSON")


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Convenience access
settings = get_settings()