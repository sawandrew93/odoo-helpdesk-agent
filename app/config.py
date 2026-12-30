# app/config.py
# Configuration management - simple class with env loading (no pydantic BaseSettings)
import os
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

# Load .env file
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _get_env(key: str, default: str = None) -> str:
    """Get environment variable with optional default."""
    value = os.getenv(key)
    if value is None and default is not None:
        return default
    if value is None:
        raise ValueError(f"Required environment variable {key} not set")
    return value


def _get_env_bool(key: str, default: bool = False) -> bool:
    """Get environment variable as boolean."""
    value = os.getenv(key)
    if value is None:
        return default
    return value.lower() in ("true", "1", "yes", "on")


def _get_env_int(key: str, default: int = 0) -> int:
    """Get environment variable as integer."""
    value = os.getenv(key)
    if value is None:
        return default
    return int(value)


def _get_env_float(key: str, default: float = 0.0) -> float:
    """Get environment variable as float."""
    value = os.getenv(key)
    if value is None:
        return default
    return float(value)


class Settings:
    """Application settings loaded from environment variables."""

    def __init__(self):
        # --- Environment ---
        self.environment = _get_env("ENVIRONMENT", "local")
        self.log_level = _get_env("LOG_LEVEL", "INFO")

        # --- Odoo ---
        self.odoo_url = _get_env("ODOO_URL")
        self.odoo_db = _get_env("ODOO_DB")
        # Username not needed - API key only authentication via /json/2 endpoint
        self.odoo_api_key = _get_env("ODOO_API_KEY")
        # Dedicated API user login (optional) - used to attribute AI log notes to this user
        self.odoo_api_user_login = os.getenv("ODOO_API_USER_LOGIN")

        # Polling settings
        self.polling_enabled = _get_env_bool("POLLING_ENABLED", True)
        self.polling_interval_seconds = _get_env_int("POLLING_INTERVAL_SECONDS", 60)
        self.polling_batch_size = _get_env_int("POLLING_BATCH_SIZE", 50)

        # --- Database ---
        self.database_url = _get_env("DATABASE_URL")

        # --- Vector Backend ---
        self.vector_backend = _get_env("VECTOR_BACKEND", "qdrant")
        self.qdrant_url = _get_env("QDRANT_URL", "http://localhost:6333")
        self.qdrant_api_key = os.getenv("QDRANT_API_KEY")

        # --- Google Sheets ---
        self.google_sheets_url = _get_env("GOOGLE_SHEETS_URL")
        self.google_service_account_key_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_KEY_PATH")
        self.google_service_account_key_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_KEY_JSON")

        # --- Embeddings & LLM (Ollama) ---
        self.ollama_host = _get_env("OLLAMA_HOST", "http://localhost:11434")
        self.ollama_api_key = os.getenv("OLLAMA_API_KEY")

        # Different models for different tasks (quality vs speed tradeoff)
        self.kb_llm_model = os.getenv("KB_LLM_MODEL", "gpt-oss-20b")      # KB extraction, drift (quality)
        self.drift_llm_model = os.getenv("DRIFT_LLM_MODEL", "gpt-oss-20b") # Drift detection (quality)
        self.responder_model = os.getenv("RESPONDER_MODEL", "llama3.1:8b")  # Log notes (speed)
        self.ollama_model = self.responder_model  # Backward compat

        self.embedding_model = _get_env("EMBEDDING_MODEL", "bge-m3:latest")

        # Embedding dimension (auto-detected from model name, or override via EMBEDDING_DIM)
        # bge-m3:latest = 1024, nomic-embed-text:latest = 768
        self.embedding_dim = _get_env_int("EMBEDDING_DIM", self._default_embedding_dim())

        # --- Agent Behavior ---
        self.agent_log_prefix = _get_env("AGENT_LOG_PREFIX", "[AI Agent] ")
        self.default_assignee_team = _get_env("DEFAULT_ASSIGNEE_TEAM", "Helpdesk")
        self.default_assignee_user = _get_env("DEFAULT_ASSIGNEE_USER", "helpdesk@company.com")
        self.drift_check_hours = _get_env_int("DRIFT_CHECK_HOURS", 24)
        self.top_k_matches = _get_env_int("TOP_K_MATCHES", 3)
        self.similarity_threshold = _get_env_float("SIMILARITY_THRESHOLD", 0.40)

        # --- Huawei Cloud ---
        self.huawei_project_id = os.getenv("HUAWEI_PROJECT_ID")
        self.huawei_region = os.getenv("HUAWEI_REGION")
        self.functiongraph_app_name = os.getenv("FUNCTIONGRAPH_APP_NAME")

        # --- App ---
        self.app_host = _get_env("APP_HOST", "0.0.0.0")
        self.app_port = _get_env_int("APP_PORT", 8000)

    @property
    def is_local(self) -> bool:
        return self.environment == "local"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def get_google_credentials(self) -> dict:
        """Get Google credentials from file or JSON env var."""
        import json
        if self.google_service_account_key_json:
            return json.loads(self.google_service_account_key_json)
        if self.google_service_account_key_path:
            path = Path(self.google_service_account_key_path)
            if path.exists():
                return json.loads(path.read_text())
        raise ValueError("Google credentials not found. Set GOOGLE_SERVICE_ACCOUNT_KEY_PATH or GOOGLE_SERVICE_ACCOUNT_KEY_JSON")

    def _default_embedding_dim(self) -> int:
        """Auto-detect embedding dimension from model name."""
        model = self.embedding_model.lower()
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
        # Default to 768 for unknown models
        return 768


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Convenience access
settings = get_settings()