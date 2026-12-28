"""对话问答相关 schema。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel, UtcDateTime


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    kb_ids: list[int] | None = None
    conversation_id: int | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    use_cache: bool = True


class Citation(BaseModel):
    index: int
    chunk_id: int
    document_id: int
    document_title: str
    section: str = ""
    snippet: str = ""
    content: str = ""
    vector_score: float = 0.0
    keyword_score: float = 0.0
    fusion_score: float = 0.0
    rerank_score: float = 0.0
    used: bool = False


class ChatResponse(BaseModel):
    conversation_id: int
    user_message_id: int
    assistant_message_id: int
    answer: str
    citations: list[Citation] = []
    latency_ms: int = 0
    first_token_ms: int | None = None
    cached: bool = False
    llm_provider: str = ""
    llm_model: str = ""
    no_context: bool = False


class ChatMeta(BaseModel):
    conversation_id: int
    user_message_id: int


class SourcesEvent(BaseModel):
    citations: list[Citation]
    cached: bool = False


class DeltaEvent(BaseModel):
    content: str


class MessageOut(ORMModel):
    id: int
    conversation_id: int
    role: str
    content: str
    citations: list[Citation] = []
    cached: bool = False
    latency_ms: int | None = None
    first_token_ms: int | None = None
    feedback: str | None = None
    created_at: UtcDateTime


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    kb_ids: list[int] | None = None


class ConversationOut(ORMModel):
    id: int
    title: str
    kb_ids: list[int] = []
    message_count: int = 0
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut] = []


class FeedbackRequest(BaseModel):
    feedback: Literal["helpful", "unhelpful"] | None = None
