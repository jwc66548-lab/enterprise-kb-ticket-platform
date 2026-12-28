"""知识库 / 文档 / 检索相关 schema。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel, UtcDateTime


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)


class KnowledgeBaseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class KnowledgeBaseOut(ORMModel):
    id: int
    name: str
    description: str = ""
    document_count: int = 0
    chunk_count: int = 0
    failed_count: int = 0
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ChunkOut(ORMModel):
    id: int
    chunk_index: int
    section: str = ""
    page_no: int | None = None
    content: str
    char_start: int = 0
    char_end: int = 0
    token_count: int = 0


class DocumentOut(ORMModel):
    id: int
    kb_id: int
    title: str
    filename: str
    file_type: str
    size_bytes: int
    status: str
    error_message: str | None = None
    chunk_count: int
    created_at: UtcDateTime
    updated_at: UtcDateTime


class DocumentDetail(DocumentOut):
    chunks: list[ChunkOut] = []


class DocumentListResponse(BaseModel):
    total: int
    items: list[DocumentOut]


class RejectedFile(BaseModel):
    filename: str
    reason: str


class UploadResult(BaseModel):
    kb_id: int
    created: list[DocumentOut] = []
    duplicated: list[DocumentOut] = []
    rejected: list[RejectedFile] = []


class SearchHit(BaseModel):
    chunk_id: int
    document_id: int
    document_title: str
    section: str = ""
    content: str
    vector_score: float = 0.0
    keyword_score: float = 0.0
    fusion_score: float = 0.0
    rerank_score: float = 0.0


class SearchResponse(BaseModel):
    query: str
    hits: list[SearchHit]
    latency_ms: float
