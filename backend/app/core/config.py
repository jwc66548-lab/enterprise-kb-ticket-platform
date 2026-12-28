"""应用配置：基于 pydantic-settings，统一从环境变量 / .env 读取。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---------- 应用 ----------
    app_name: str = "企业知识库智能问答与工单协同平台"
    env: str = "dev"
    api_prefix: str = "/api"
    log_level: str = "INFO"
    log_json: bool = True
    docs_enabled: bool = True

    # ---------- 数据库 ----------
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'app.db').as_posix()}"
    db_echo: bool = False

    # ---------- Redis 缓存 ----------
    redis_url: str | None = None
    answer_cache_ttl: int = 3600
    session_cache_ttl: int = 1800
    use_answer_cache: bool = True

    # ---------- 大模型（OpenAI 兼容协议） ----------
    llm_provider: str = "auto"  # auto | deepseek | openai | offline
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model: str = "deepseek-chat"
    llm_temperature: float = 0.2
    llm_max_tokens: int = 1024
    llm_timeout: float = 60.0

    # ---------- 向量化 ----------
    embedding_provider: str = "auto"  # auto | openai | local
    embedding_api_key: str | None = None
    embedding_base_url: str | None = None
    embedding_model: str = "text-embedding-3-small"
    local_embedding_dim: int = 512

    # ---------- RAG 参数 ----------
    chunk_size: int = 500
    chunk_overlap: int = 80
    vector_top_k: int = 12
    keyword_top_k: int = 12
    rerank_top_n: int = 5
    max_context_chars: int = 3600
    history_turns: int = 3
    min_rerank_score: float = 0.05
    # 相关性门控：向量模型不同相似度分布差异较大，使用 OpenAI embedding 时可适当调高（如 0.35）
    min_vector_score: float = 0.15
    min_query_coverage: float = 0.25
    rrf_k: int = 60
    max_question_chars: int = 1000
    rerank_strategy: str = "heuristic"  # heuristic | llm

    # ---------- 上传 ----------
    upload_dir: Path = BACKEND_DIR / "data" / "uploads"
    demo_docs_dir: Path = BACKEND_DIR / "data" / "demo_docs"
    max_upload_mb: int = 20
    allowed_extensions: list[str] = [".pdf", ".docx", ".md", ".markdown", ".txt"]

    # ---------- 工单 ----------
    ticket_assignees: list[str] = ["值班客服-1", "值班客服-2", "值班客服-3"]

    # ---------- CORS ----------
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # ---------- 启动 ----------
    seed_demo: bool = False

    # ------------------------------------------------------------------
    def ensure_dirs(self) -> None:
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        if self.is_sqlite:
            db_path = self.database_url.split("///", 1)[-1]
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def resolved_llm(self) -> tuple[str, str | None, str | None]:
        """返回 (provider, base_url, api_key)；未配置 Key 时降级为 offline。"""
        provider = (self.llm_provider or "auto").lower()
        key = self.llm_api_key
        base = self.llm_base_url
        if provider == "auto":
            if not key:
                return "offline", None, None
            provider = (
                "deepseek"
                if (base and "deepseek" in base) or self.llm_model.lower().startswith("deepseek")
                else "openai"
            )
        if provider == "offline" or not key:
            return "offline", None, None
        if not base:
            base = "https://api.deepseek.com/v1" if provider == "deepseek" else "https://api.openai.com/v1"
        return provider, base.rstrip("/"), key

    def resolved_embedding(self) -> tuple[str, str | None, str | None]:
        """返回 (provider, base_url, api_key)；未配置 Key 时使用本地哈希向量。"""
        provider = (self.embedding_provider or "auto").lower()
        key = self.embedding_api_key
        base = self.embedding_base_url
        if provider == "auto":
            if not key:
                return "local", None, None
            provider = "openai"
        if provider == "local" or not key:
            return "local", None, None
        if not base:
            base = "https://api.openai.com/v1"
        return provider, base.rstrip("/"), key


@lru_cache
def get_settings() -> Settings:
    return Settings()
