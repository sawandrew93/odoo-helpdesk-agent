# app/config.py
# Configuration management using Pydantic Settings
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Environment ---
    environment: str = Field(default="local", alias="ENVIRONMENT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # --- Odoo ---
    odoo_url: str = Field(alias="ODOO_URL")
    odoo_db: str = Field(alias="ODOO_DB")
    odoo_username: str = Field(alias="ODOO_USERNAME")
    odoo_api_key: str = Field(alias="ODOO_API_KEY")

    # --- Database ---
    database_url: str = Field(alias="DATABASE_URL")

    # --- Vector Backend ---
    vector_backend: str = Field(default="qdrant", alias="VECTOR_BACKEND")  # qdrant, pgvector
    qdrant_url: str = Field(default="http://localhost:6333", alias="QDRANT_URL")
    qdrant_api_key: Optional[str] = Field(default=None, alias="QDRANT_API_KEY")

    # --- Google Sheets ---
    google_sheets_url: str = Field(alias="GOOGLE_SHEETS_URL")
    google_service_account_key_path: Optional[str] = Field(
        default=None, alias="GOOGLE_SERVICE_ACCOUNT_KEY_PATH"
    )
    google_service_account_key_json: Optional[str] = Field(
        default=None, alias="GOOGLE_SERVICE_ACCOUNT_KEY_JSON"
    )

    # --- Embeddings ---
    embedding_model: str = Field(default="all-MiniLM-L6-v2", alias="EMBEDDING_MODEL")

    # --- Agent Behavior ---
    agent_log_prefix: str = Field(default="[AI Agent] ", alias="AGENT_LOG_PREFIX")
    default_assignee_team: str = Field(default="Helpdesk", alias="DEFAULT_ASSIGNEE_TEAM")
    default_assignee_user: str = Field(default="helpdesk@company.com", alias="DEFAULT_ASSIGNEE_USER")
    drift_check_hours: int = Field(default=24, alias="DRIFT_CHECK_HOURS")
    top_k_matches: int = Field(default=3, alias="TOP_K_MATCHES")
    similarity_threshold: float = Field(default=0.75, alias="SIMILARITY_THRESHOLD")

    # --- Huawei Cloud ---
    huawei_project_id: Optional[str] = Field(default=None, alias="HUAWEI_PROJECT_ID")
    huawei_region: Optional[str] = Field(default=None, alias="HUAWEI_REGION")
    functiongraph_app_name: Optional[str] = Field(default=None, alias="FUNCTIONGRAPH_APP_NAME")

    # --- App ---
    app_host: str = Field(default="0.0.0.0", alias="APP_HOST")
    app_port: int = Field(default=8000, alias="APP_PORT")

    @property
    def is_local(self) -> bool:
        return self.environment == "local"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def get_google_credentials(self) -> dict:
        """Get Google credentials from file or JSON env var."""
        if self.google_service_account_key_json:
            import json
            return json.loads(self.google_service_account_key_json)
        if self.google_service_account_key_path:
            path = Path(self.google_service_account_key_path)
            if path.exists():
                import json
                return json.loads(path.read_text())
        raise ValueError("Google credentials not found. Set GOOGLE_SERVICE_ACCOUNT_KEY_PATH or GOOGLE_SERVICE_ACCOUNT_KEY_JSON")


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Convenience access
settings = get_settings()