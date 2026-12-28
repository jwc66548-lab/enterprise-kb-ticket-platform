"""对话问答（SSE 流式 + 同步）、会话历史、反馈接口。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_container, get_db
from app.core.exceptions import AppError, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.db.models import Conversation, Message, utcnow
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    FeedbackRequest,
    MessageOut,
)
from app.services.container import Container
from app.services.prompts import SUGGESTED_QUESTIONS

logger = get_logger("app.api.chat")
router = APIRouter(tags=["问答"])


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/chat/stream")
async def chat_stream(payload: ChatRequest, container: Container = Depends(get_container)):
    """SSE 流式问答。事件类型: meta → sources → delta* → done，异常时发送 error。"""

    async def event_generator():
        try:
            async for event in container.rag.astream(payload):
                yield _sse(event["event"], event["data"])
        except AppError as exc:
            yield _sse("error", {"code": exc.code, "message": exc.message})
        except Exception:  # 生成器内兜底，保证前端能收到错误事件
            logger.exception("流式问答发生未捕获异常")
            yield _sse("error", {"code": "internal_error", "message": "服务内部错误，请稍后重试"})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat/ask", response_model=ChatResponse)
async def chat_ask(payload: ChatRequest, container: Container = Depends(get_container)):
    """同步问答接口（评测脚本、第三方集成使用）。"""
    return await container.rag.aanswer(payload)


@router.get("/chat/suggestions", response_model=list[str])
def chat_suggestions():
    return SUGGESTED_QUESTIONS


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------
@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(Conversation).order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(limit)).all()
    return [ConversationOut.model_validate(c) for c in rows]


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(payload: ConversationCreate, db: Session = Depends(get_db)):
    conv = Conversation(title=(payload.title or "新会话").strip() or "新会话", kb_ids=payload.kb_ids or [])
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return ConversationOut.model_validate(conv)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: int, db: Session = Depends(get_db)):
    conv = db.scalar(
        select(Conversation).options(selectinload(Conversation.messages)).where(Conversation.id == conversation_id)
    )
    if conv is None:
        raise NotFoundError("会话不存在")
    return ConversationDetail.model_validate(conv)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError("会话不存在")
    db.delete(conv)
    db.commit()
    return Response(status_code=204)


@router.patch("/messages/{message_id}/feedback", response_model=MessageOut)
def update_message_feedback(message_id: int, payload: FeedbackRequest, db: Session = Depends(get_db)):
    message = db.get(Message, message_id)
    if message is None:
        raise NotFoundError("消息不存在")
    if message.role != "assistant":
        raise ValidationError("只能对助手回答进行反馈")
    message.feedback = payload.feedback
    db.commit()
    db.refresh(message)
    return MessageOut.model_validate(message)
