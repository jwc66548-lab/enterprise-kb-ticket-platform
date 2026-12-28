"""工单相关 schema 与常量。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel, UtcDateTime

TicketStatus = Literal["open", "in_progress", "pending", "resolved", "closed"]
TicketPriority = Literal["low", "medium", "high", "urgent"]

TICKET_STATUSES: tuple[str, ...] = ("open", "in_progress", "pending", "resolved", "closed")
TICKET_PRIORITIES: tuple[str, ...] = ("low", "medium", "high", "urgent")
TICKET_CATEGORIES: tuple[str, ...] = ("账号与权限", "费用报销", "人事考勤", "产品使用", "退款售后", "技术故障", "其他")


class TicketCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=5000)
    category: str = Field(default="其他", max_length=32)
    priority: TicketPriority = "medium"
    kb_id: int | None = None
    conversation_id: int | None = None
    assignee: str | None = Field(default=None, max_length=64)


class TicketFromMessage(BaseModel):
    message_id: int
    title: str | None = Field(default=None, max_length=255)
    category: str | None = Field(default=None, max_length=32)
    priority: TicketPriority | None = None


class TicketUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    category: str | None = Field(default=None, max_length=32)
    priority: TicketPriority | None = None
    assignee: str | None = Field(default=None, max_length=64)


class TicketTransition(BaseModel):
    status: TicketStatus
    actor: str = Field(default="agent", max_length=80)
    note: str = Field(default="", max_length=1000)


class TicketEventOut(ORMModel):
    id: int
    ticket_id: int
    action: str
    actor: str
    note: str = ""
    created_at: UtcDateTime


class TicketOut(ORMModel):
    id: int
    code: str
    title: str
    description: str
    category: str
    priority: str
    status: str
    assignee: str | None = None
    kb_id: int | None = None
    conversation_id: int | None = None
    message_id: int | None = None
    created_by: str
    resolved_at: UtcDateTime | None = None
    created_at: UtcDateTime
    updated_at: UtcDateTime


class TicketDetail(TicketOut):
    events: list[TicketEventOut] = []


class TicketListResponse(BaseModel):
    total: int
    items: list[TicketOut]


class SimilarTicket(BaseModel):
    id: int
    code: str
    title: str
    status: str
    similarity: float


class TicketStats(BaseModel):
    total: int
    by_status: dict[str, int]
    by_priority: dict[str, int]
