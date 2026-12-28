"""健康检查与概览指标 schema。"""

from __future__ import annotations

from pydantic import BaseModel


class LLMInfo(BaseModel):
    provider: str
    model: str
    mode: str  # remote | offline


class EmbeddingInfo(BaseModel):
    provider: str
    model: str
    dim: int


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    env: str
    database: str
    cache_backend: str
    llm: LLMInfo
    embedding: EmbeddingInfo
    chunks: int
    vectors: int


class MetricsOverview(BaseModel):
    knowledge_bases: int
    documents_total: int
    documents_ready: int
    documents_failed: int
    chunks_total: int
    vectors_total: int
    conversations_total: int
    messages_total: int
    tickets_total: int
    tickets_by_status: dict[str, int]
    tickets_by_priority: dict[str, int]
    avg_latency_ms: float
    p95_latency_ms: float
    cache_hit_rate: float
    citation_rate: float
    cache_backend: str
    llm: LLMInfo
    embedding: EmbeddingInfo
