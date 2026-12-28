"""RAG 问答服务：缓存 → 混合检索 → 上下文截断 → Prompt 组装 → 流式生成 → 引用溯源 → 落库。"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import AsyncIterator

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger
from app.db.models import Conversation, KnowledgeBase, Message, utcnow
from app.schemas.chat import ChatRequest, ChatResponse, Citation
from app.services.cache import BaseCache
from app.services.llm import BaseLLM
from app.services.prompts import NO_CONTEXT_ANSWER, SYSTEM_PROMPT, USER_PROMPT_TEMPLATE
from app.services.retriever import HybridRetriever
from app.services.text import normalize_question
from app.services.types import Candidate

logger = get_logger("app.rag")

CITATION_MARK_RE = re.compile(r"\[(\d{1,2})\]")


def _snippet(content: str, limit: int = 180) -> str:
    text = content.strip().replace("\n", " ")
    text = re.sub(r"\s+", " ", text)
    return text if len(text) <= limit else text[:limit] + "…"


def _chunk_text(text: str, size: int = 12) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]


def build_context(candidates: list[Candidate], max_chars: int) -> tuple[str, list[Candidate]]:
    """按字符预算拼接参考资料，超长时截断并丢弃后续片段（保持编号与引用一致）。"""
    blocks: list[str] = []
    used: list[Candidate] = []
    total = 0
    for idx, cand in enumerate(candidates, start=1):
        header = f"[{idx}] 来源：《{cand.document_title}》"
        if cand.section:
            header += f" - {cand.section}"
        block = f"{header}\n{cand.content.strip()}"
        remaining = max_chars - total
        if remaining <= 120:
            break
        if len(block) > remaining:
            block = block[:remaining].rstrip() + "…"
        blocks.append(block)
        used.append(cand)
        total += len(block) + 2
    return "\n\n".join(blocks), used


class RAGService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        retriever: HybridRetriever,
        llm: BaseLLM,
        cache: BaseCache,
        settings: Settings,
    ):
        self._sf = session_factory
        self.retriever = retriever
        self.llm = llm
        self.cache = cache
        self.settings = settings

    # ------------------------------------------------------------------
    # 会话与缓存辅助
    # ------------------------------------------------------------------
    def _get_or_create_conversation(
        self, db: Session, conversation_id: int | None, question: str, kb_ids: list[int]
    ) -> Conversation:
        if conversation_id is not None:
            conv = db.get(Conversation, conversation_id)
            if conv is None:
                raise NotFoundError("会话不存在或已被删除")
            return conv
        title = question.strip().replace("\n", " ")[:28]
        if len(question.strip()) > 28:
            title += "…"
        conv = Conversation(title=title or "新会话", kb_ids=kb_ids)
        db.add(conv)
        db.commit()
        db.refresh(conv)
        return conv

    def _cache_key(self, question: str, kb_ids: list[int], top_k: int) -> str:
        raw = "|".join(
            [
                normalize_question(question),
                ",".join(str(k) for k in kb_ids),
                str(top_k),
                self.llm.provider,
                self.llm.model,
                self.retriever.embedder.model_key,
            ]
        )
        return "qa:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def _recent_history(self, db: Session, conversation_id: int, before_message_id: int) -> list[Message]:
        limit = max(0, self.settings.history_turns) * 2
        if limit == 0:
            return []
        rows = db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id, Message.id < before_message_id)
            .order_by(Message.id.desc())
            .limit(limit)
        ).all()
        return list(reversed(rows))

    def _build_messages(
        self, history: list[Message], question: str, context: str, no_context: bool
    ) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for msg in history:
            if msg.role in ("user", "assistant"):
                messages.append({"role": msg.role, "content": msg.content[:600]})
        if no_context:
            messages.append({"role": "user", "content": question})
        else:
            messages.append(
                {"role": "user", "content": USER_PROMPT_TEMPLATE.format(context=context, question=question)}
            )
        return messages

    def _build_citations(self, candidates: list[Candidate]) -> list[Citation]:
        citations: list[Citation] = []
        for idx, cand in enumerate(candidates, start=1):
            citations.append(
                Citation(
                    index=idx,
                    chunk_id=cand.chunk_id,
                    document_id=cand.document_id,
                    document_title=cand.document_title,
                    section=cand.section,
                    snippet=_snippet(cand.content),
                    content=cand.content,
                    vector_score=round(cand.vector_score, 4),
                    keyword_score=round(cand.keyword_score, 4),
                    fusion_score=round(cand.fusion_score, 6),
                    rerank_score=round(cand.rerank_score, 4),
                    used=False,
                )
            )
        return citations

    @staticmethod
    def _mark_used(citations: list[Citation], answer: str, no_context: bool) -> list[Citation]:
        """根据回答中的 [n] 标记计算实际被引用的来源。"""
        if not citations:
            return citations
        if no_context:
            for c in citations:
                c.used = False
            return citations
        marked = {int(m) for m in CITATION_MARK_RE.findall(answer)}
        for c in citations:
            c.used = c.index in marked
        if not any(c.used for c in citations):
            # 模型未输出引用标记时，默认将最相关来源记为已引用
            citations[0].used = True
        return citations

    def _save_assistant_message(
        self,
        db: Session,
        conv: Conversation,
        answer: str,
        citations: list[Citation],
        latency_ms: int,
        first_token_ms: int | None,
        cached: bool,
    ) -> Message:
        message = Message(
            conversation_id=conv.id,
            role="assistant",
            content=answer,
            citations=[c.model_dump() for c in citations],
            cached=cached,
            latency_ms=latency_ms,
            first_token_ms=first_token_ms,
        )
        db.add(message)
        conv.message_count = (conv.message_count or 0) + 1
        conv.updated_at = utcnow()
        db.commit()
        db.refresh(message)
        return message

    # ------------------------------------------------------------------
    # 主流程：流式问答
    # ------------------------------------------------------------------
    async def astream(self, request: ChatRequest) -> AsyncIterator[dict]:
        """产出事件: meta / sources / delta / done / error。"""
        db = self._sf()
        try:
            question = (request.question or "").strip()
            if not question:
                raise ValidationError("问题不能为空")
            question = question[: self.settings.max_question_chars]

            kb_ids = self.retriever.resolve_kb_ids(db, request.kb_ids)
            top_k = request.top_k or self.settings.rerank_top_n

            conv = self._get_or_create_conversation(db, request.conversation_id, question, kb_ids)
            if request.kb_ids:
                conv.kb_ids = kb_ids

            # 先落用户消息，保证即使生成失败对话历史也完整
            user_msg = Message(conversation_id=conv.id, role="user", content=question, citations=[])
            db.add(user_msg)
            conv.message_count = (conv.message_count or 0) + 1
            conv.updated_at = utcnow()
            db.commit()
            db.refresh(user_msg)

            t0 = time.perf_counter()
            yield {
                "event": "meta",
                "data": {"conversation_id": conv.id, "user_message_id": user_msg.id},
            }

            # ---------- 1) 高频问答缓存 ----------
            cache_key = self._cache_key(question, kb_ids, top_k)
            cached_payload = None
            if request.use_cache and self.settings.use_answer_cache:
                cached_payload = self.cache.get_json(cache_key)

            if cached_payload:
                self.cache.incr("stats:cache_hit")
                cached_answer = cached_payload["answer"]
                cached_citations = [Citation(**c) for c in cached_payload["citations"]]
                for c in cached_citations:
                    c.used = False
                self._mark_used(cached_citations, cached_answer, not cached_citations)
                yield {
                    "event": "sources",
                    "data": {"citations": [c.model_dump() for c in cached_citations], "cached": True},
                }
                for piece in _chunk_text(cached_answer):
                    yield {"event": "delta", "data": {"content": piece}}
                latency_ms = int((time.perf_counter() - t0) * 1000)
                assistant = self._save_assistant_message(
                    db, conv, cached_answer, cached_citations, latency_ms, 0, cached=True
                )
                response = ChatResponse(
                    conversation_id=conv.id,
                    user_message_id=user_msg.id,
                    assistant_message_id=assistant.id,
                    answer=cached_answer,
                    citations=cached_citations,
                    latency_ms=latency_ms,
                    first_token_ms=0,
                    cached=True,
                    llm_provider=self.llm.provider,
                    llm_model=self.llm.model,
                    no_context=not cached_citations,
                )
                yield {"event": "done", "data": response.model_dump(mode="json")}
                return

            self.cache.incr("stats:cache_miss")

            # ---------- 2) 混合检索 ----------
            candidates = self.retriever.search(db, question, kb_ids=kb_ids, top_k=top_k)
            context, used_candidates = build_context(candidates, self.settings.max_context_chars)
            citations = self._build_citations(used_candidates)
            no_context = not used_candidates

            yield {
                "event": "sources",
                "data": {"citations": [c.model_dump() for c in citations], "cached": False},
            }

            # ---------- 3) 生成回答 ----------
            history = self._recent_history(db, conv.id, user_msg.id)
            messages = self._build_messages(history, question, context, no_context)
            first_token_ms: int | None = None
            parts: list[str] = []

            if no_context:
                for piece in _chunk_text(NO_CONTEXT_ANSWER):
                    parts.append(piece)
                    yield {"event": "delta", "data": {"content": piece}}
            else:
                async for delta in self.llm.astream(messages):
                    if first_token_ms is None:
                        first_token_ms = int((time.perf_counter() - t0) * 1000)
                    parts.append(delta)
                    yield {"event": "delta", "data": {"content": delta}}

            answer = "".join(parts).strip()
            if not answer:
                raise ValidationError("模型未返回有效内容，请稍后重试")
            citations = self._mark_used(citations, answer, no_context)

            # ---------- 4) 落库 + 写缓存 ----------
            latency_ms = int((time.perf_counter() - t0) * 1000)
            assistant = self._save_assistant_message(
                db, conv, answer, citations, latency_ms, first_token_ms, cached=False
            )
            if not no_context and self.settings.use_answer_cache:
                self.cache.set_json(
                    cache_key,
                    {"answer": answer, "citations": [c.model_dump() for c in citations]},
                    ttl=self.settings.answer_cache_ttl,
                )

            response = ChatResponse(
                conversation_id=conv.id,
                user_message_id=user_msg.id,
                assistant_message_id=assistant.id,
                answer=answer,
                citations=citations,
                latency_ms=latency_ms,
                first_token_ms=first_token_ms,
                cached=False,
                llm_provider=self.llm.provider,
                llm_model=self.llm.model,
                no_context=no_context,
            )
            logger.info(
                "问答完成",
                extra={
                    "conversation_id": conv.id,
                    "latency_ms": latency_ms,
                    "first_token_ms": first_token_ms,
                    "candidates": len(candidates),
                    "used": sum(1 for c in citations if c.used),
                    "no_context": no_context,
                },
            )
            yield {"event": "done", "data": response.model_dump(mode="json")}
        finally:
            db.close()

    async def aanswer(self, request: ChatRequest) -> ChatResponse:
        """非流式入口：消费流式事件并返回完整结果（供 /chat/ask 与评测脚本使用）。"""
        final: ChatResponse | None = None
        async for event in self.astream(request):
            if event["event"] == "done":
                final = ChatResponse.model_validate(event["data"])
            if event["event"] == "error":
                raise ValidationError(event["data"].get("message", "问答失败"))
        if final is None:
            raise ValidationError("问答未返回结果")
        return final

    # ------------------------------------------------------------------
    def ensure_kb_scope(self, db: Session, kb_ids: list[int] | None) -> list[int]:
        ids = self.retriever.resolve_kb_ids(db, kb_ids)
        if kb_ids:
            existing = set(db.scalars(select(KnowledgeBase.id).where(KnowledgeBase.id.in_(ids))).all())
            missing = [k for k in ids if k not in existing]
            if missing:
                raise NotFoundError(f"知识库不存在: {missing}")
        return ids
