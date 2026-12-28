"""工单接口：列表 / 创建 / 转工单 / 更新 / 状态流转 / 事件 / 相似工单。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_db
from app.schemas.ticket import (
    SimilarTicket,
    TicketCreate,
    TicketDetail,
    TicketEventOut,
    TicketFromMessage,
    TicketListResponse,
    TicketOut,
    TicketStats,
    TicketTransition,
    TicketUpdate,
)
from app.services.container import Container

router = APIRouter(prefix="/tickets", tags=["工单"])


@router.get("", response_model=TicketListResponse)
def list_tickets(
    status: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    category: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    items, total = container.tickets.list_tickets(
        db, status=status, priority=priority, category=category, keyword=q, limit=limit, offset=offset
    )
    return TicketListResponse(total=total, items=[TicketOut.model_validate(t) for t in items])


@router.get("/stats", response_model=TicketStats)
def ticket_stats(db: Session = Depends(get_db), container: Container = Depends(get_container)):
    return TicketStats(**container.tickets.stats(db))


@router.get("/similar", response_model=list[SimilarTicket])
def similar_tickets(
    text: str = Query(min_length=2, max_length=2000),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    return [SimilarTicket(**row) for row in container.tickets.find_similar(db, text)]


@router.post("", response_model=TicketOut, status_code=201)
def create_ticket(payload: TicketCreate, db: Session = Depends(get_db), container: Container = Depends(get_container)):
    ticket = container.tickets.create_ticket(db, payload)
    return TicketOut.model_validate(ticket)


@router.post("/from-message", response_model=TicketOut, status_code=201)
def create_ticket_from_message(
    payload: TicketFromMessage, db: Session = Depends(get_db), container: Container = Depends(get_container)
):
    """把一次 AI 回答升级为人工工单（自动带出问题、AI 回答与引用来源）。"""
    ticket = container.tickets.create_from_message(db, payload)
    return TicketOut.model_validate(ticket)


@router.get("/{ticket_id}", response_model=TicketDetail)
def get_ticket(ticket_id: int, db: Session = Depends(get_db), container: Container = Depends(get_container)):
    ticket = container.tickets.get_ticket(db, ticket_id)
    return TicketDetail(
        **TicketOut.model_validate(ticket).model_dump(),
        events=[TicketEventOut.model_validate(e) for e in ticket.events],
    )


@router.patch("/{ticket_id}", response_model=TicketOut)
def update_ticket(
    ticket_id: int,
    payload: TicketUpdate,
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    ticket = container.tickets.update_ticket(db, ticket_id, payload)
    return TicketOut.model_validate(ticket)


@router.post("/{ticket_id}/transition", response_model=TicketDetail)
def transition_ticket(
    ticket_id: int,
    payload: TicketTransition,
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    ticket = container.tickets.transition(db, ticket_id, payload)
    return TicketDetail(
        **TicketOut.model_validate(ticket).model_dump(),
        events=[TicketEventOut.model_validate(e) for e in ticket.events],
    )


@router.get("/{ticket_id}/events", response_model=list[TicketEventOut])
def list_ticket_events(ticket_id: int, db: Session = Depends(get_db), container: Container = Depends(get_container)):
    ticket = container.tickets.get_ticket(db, ticket_id)
    return [TicketEventOut.model_validate(e) for e in ticket.events]
