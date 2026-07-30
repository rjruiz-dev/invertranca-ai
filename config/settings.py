"""Configuración centralizada de la aplicación usando Pydantic Settings.

Todos los límites de tokens y la configuración de servicios viven acá.
Las variables de entorno se cargan desde el archivo .env al arrancar.
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración de la aplicación, cargada desde variables de entorno y archivo .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Rutas ───────────────────────────────────────────────────────────
    PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
    DATA_DIR: Path = PROJECT_ROOT / "data"
    CHROMA_DIR: Path = DATA_DIR / "chroma_db"
    SQLITE_PATH: str = str(DATA_DIR / "invertranca.db")
    STORAGE_DIR: Path = PROJECT_ROOT / "storage"

    # ── Servicio ────────────────────────────────────────────────────────
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    CHAINLIT_PORT: int = 8001
    LOG_LEVEL: str = "INFO"

    # ── LLM / Gemini ───────────────────────────────────────────────────
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.0-flash"
    GEMINI_EMBEDDING_MODEL: str = "models/gemini-embedding-001"

    # ── HuggingFace (embedding fallback) ─────────────────────────────────
    HF_TOKEN: str = ""
    # Modelo MULTILINGÜE a propósito. El anterior
    # (`all-MiniLM-L6-v2`) está entrenado solo en inglés, y como este es el
    # fallback que corre cuando no hay GEMINI_API_KEY, todo el RAG sobre
    # documentos en español quedaba degradado: preguntar por "caución" no
    # recuperaba el PDF de cauciones sino fragmentos sin relación. Este
    # modelo cubre 50+ idiomas con el mismo tamaño y latencia.
    #
    # OJO: cambiar de modelo obliga a RE-INGESTAR. Los vectores guardados
    # se generaron con el modelo anterior y no son comparables con los
    # nuevos; mezclarlos degrada la búsqueda en silencio.
    HF_EMBEDDING_MODEL: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    # ── OpenCode Go (LLM primario — compatible con OpenAI) ───────────────
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://opencode.ai/zen/go/v1"
    LLM_MODEL: str = "opencode-go/deepseek-v4-pro"
    LLM_TEMPERATURE: float = 0.3
    LLM_MAX_TOKENS: int = 1024
    LLM_COST_PER_1M_TOKENS: float = 0.0

    # ── LangSmith ──────────────────────────────────────────────────────
    LANGSMITH_API_KEY: str = ""
    LANGSMITH_PROJECT: str = "invertranca-ai"
    LANGSMITH_ENDPOINT: str = "https://api.smith.langchain.com"
    LANGCHAIN_TRACING_V2: bool = False

    # ── Arize Phoenix ───────────────────────────────────────────────────
    PHOENIX_ENABLED: bool = True
    # Host del collector de Phoenix. Corre como servicio aparte, no dentro
    # del proceso de la API: arrancarlo in-process excede su propio timeout
    # de arranque. En Docker Compose es el nombre del servicio ("phoenix");
    # fuera de contenedores, "localhost".
    PHOENIX_HOST: str = "localhost"
    PHOENIX_PORT: int = 6006

    @property
    def PHOENIX_COLLECTOR_ENDPOINT(self) -> str:
        """URL base del collector al que se exportan las trazas."""
        return f"http://{self.PHOENIX_HOST}:{self.PHOENIX_PORT}"

    # ── ChromaDB ───────────────────────────────────────────────────────
    CHROMA_HOST: str = "localhost"
    CHROMA_PORT: int = 8002
    CHROMA_COLLECTION: str = "invertranca_course"

    # ── Control de tokens ──────────────────────────────────────────────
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

    # ── Reintentos / Agente ────────────────────────────────────────────
    MAX_RETRY_COUNT: int = 2
    INTENT_CONFIDENCE_THRESHOLD: float = 0.7

    # ── Auditoría ─────────────────────────────────────────────────────
    AUDIT_LOG_MAX_BYTES: int = 10_485_760  # 10 MiB
    AUDIT_LOG_BACKUP_COUNT: int = 5

    # ── Demo RBAC ─────────────────────────────────────────────────────
    DEMO_USER_ID: str = "demo"


settings = Settings()
