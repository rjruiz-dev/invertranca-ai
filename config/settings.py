"""Centralized application settings using Pydantic Settings.

All token caps and service configuration live here.
Environment variables are loaded from the .env file on startup.
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, loaded from environment and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Paths ──────────────────────────────────────────────────────────
    PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
    DATA_DIR: Path = PROJECT_ROOT / "data"
    CHROMA_DIR: Path = DATA_DIR / "chroma_db"
    SQLITE_PATH: str = str(DATA_DIR / "invertranca.db")
    STORAGE_DIR: Path = PROJECT_ROOT / "storage"

    # ── Service ────────────────────────────────────────────────────────
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    CHAINLIT_PORT: int = 8001
    LOG_LEVEL: str = "INFO"

    # ── LLM / Gemini ───────────────────────────────────────────────────
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.0-flash"
    GEMINI_EMBEDDING_MODEL: str = "models/gemini-embedding-001"

    # ── HuggingFace (embedding fallback) ───────────────────────────────
    HF_TOKEN: str = ""
    HF_EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"

    # ── OpenCode Go (LLM primary — OpenAI-compatible) ──────────────────
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://opencode.ai/zen/go/v1"
    LLM_MODEL: str = "opencode-go/deepseek-v4-pro"
    LLM_TEMPERATURE: float = 0.3
    LLM_MAX_TOKENS: int = 1024

    # ── LangSmith ──────────────────────────────────────────────────────
    LANGSMITH_API_KEY: str = ""
    LANGSMITH_PROJECT: str = "invertranca-ai"
    LANGSMITH_ENDPOINT: str = "https://api.smith.langchain.com"
    LANGCHAIN_TRACING_V2: bool = False

    # ── ChromaDB ───────────────────────────────────────────────────────
    CHROMA_HOST: str = "localhost"
    CHROMA_PORT: int = 8002
    CHROMA_COLLECTION: str = "invertranca_course"

    # ── Token Control ──────────────────────────────────────────────────
    MAX_RESPONSE_TOKENS: int = 512
    MAX_HISTORY_MESSAGES: int = 6
    MAX_CHUNK_TOKENS: int = 512
    CHUNK_OVERLAP: int = 100
    RETRIEVAL_K: int = 10
    RERANK_TOP_K: int = 3
    MAX_CONTEXT_TOKENS: int = 1500
    MAX_TOOL_OUTPUT_TOKENS: int = 500
    MAX_PORTFOLIO_SUMMARY_TOKENS: int = 400
    MAX_INDICATOR_TOKENS: int = 400
    MAX_ALERT_SUMMARY_TOKENS: int = 200
    MAX_THESIS_SUMMARY_TOKENS: int = 200
    MAX_RATIONALE_TOKENS: int = 200

    # ── Portfolio ──────────────────────────────────────────────────────
    CONCENTRATION_THRESHOLD: float = 0.20

    # ── Retry / Agent ──────────────────────────────────────────────────
    MAX_RETRY_COUNT: int = 2
    INTENT_CONFIDENCE_THRESHOLD: float = 0.7

    # ── Audit ──────────────────────────────────────────────────────────
    AUDIT_LOG_MAX_BYTES: int = 10_485_760  # 10 MiB
    AUDIT_LOG_BACKUP_COUNT: int = 5

    # ── Demo RBAC ─────────────────────────────────────────────────────
    DEMO_USER_ID: str = "demo"


settings = Settings()
