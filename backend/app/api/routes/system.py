"""健康检查与平台概览指标接口。"""

from __future__ import annotations

import statistics

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import __version__
from app.api.deps import get_container, get_db
from app.db.models import Conversation, Document, DocumentChunk, KnowledgeBase, Message
from app.schemas.metrics import EmbeddingInfo, HealthResponse, LLMInfo, MetricsOverview
from app.services.container import Container

router = APIRouter(tags=["系统"])


@router.get("/health", response_model=HealthResponse)
def health(db: Session = Depends(get_db), container: Container = Depends(get_container)):
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # pragma: no cover - 数据库故障时返回 degraded
        db_status = "error"
    cache_ok = container.cache.ping()
    chunks = db.scalar(select(func.count(DocumentChunk.id))) or 0
    vector_stats = container.vector_store.stats(db)
    return HealthResponse(
        status="ok" if db_status == "ok" else "degraded",
        app=container.settings.app_name,
        version=__version__,
        env=container.settings.env,
        database=db_status,
        cache_backend=container.cache.backend if cache_ok else "unavailable",
        llm=LLMInfo(provider=container.llm.provider, model=container.llm.model, mode=container.llm.mode),
        embedding=EmbeddingInfo(
            provider=container.embedder.provider,
            model=container.embedder.model,
            dim=container.embedder.dim,
        ),
        chunks=int(chunks),
        vectors=vector_stats["current_model_entries"],
    )


@router.get("/metrics/overview", response_model=MetricsOverview)
def metrics_overview(db: Session = Depends(get_db), container: Container = Depends(get_container)):
    kb_total = int(db.scalar(select(func.count(KnowledgeBase.id))) or 0)
    doc_rows = db.execute(select(Document.status, func.count(Document.id)).group_by(Document.status)).all()
    doc_by_status = {str(k): int(v) for k, v in doc_rows}
    chunks_total = int(db.scalar(select(func.count(DocumentChunk.id))) or 0)
    vectors_total = int(container.vector_store.stats(db)["current_model_entries"])
    conversations_total = int(db.scalar(select(func.count(Conversation.id))) or 0)
    messages_total = int(db.scalar(select(func.count(Message.id))) or 0)

    ticket_stats = container.tickets.stats(db)

    latencies = [
        int(v)
        for v in db.scalars(
            select(Message.latency_ms).where(Message.role == "assistant", Message.latency_ms.is_not(None))
        ).all()
    ]
    avg_latency = round(statistics.fmean(latencies), 1) if latencies else 0.0
    p95_latency = float(sorted(latencies)[min(len(latencies) - 1, int(len(latencies) * 0.95))]) if latencies else 0.0

    hits = container.cache.get_int("stats:cache_hit")
    misses = container.cache.get_int("stats:cache_miss")
    cache_hit_rate = round(hits / (hits + misses), 4) if (hits + misses) else 0.0

    assistant_messages = db.scalars(select(Message).where(Message.role == "assistant")).all()
    with_citations = 0
    cited = 0
    for message in assistant_messages:
        cites = message.citations or []
        if cites:
            with_citations += 1
            if any(c.get("used") for c in cites):
                cited += 1
    citation_rate = round(cited / with_citations, 4) if with_citations else 0.0

    return MetricsOverview(
        knowledge_bases=kb_total,
        documents_total=sum(doc_by_status.values()),
        documents_ready=doc_by_status.get("ready", 0),
        documents_failed=doc_by_status.get("failed", 0),
        chunks_total=chunks_total,
        vectors_total=vectors_total,
        conversations_total=conversations_total,
        messages_total=messages_total,
        tickets_total=ticket_stats["total"],
        tickets_by_status=ticket_stats["by_status"],
        tickets_by_priority=ticket_stats["by_priority"],
        avg_latency_ms=avg_latency,
        p95_latency_ms=p95_latency,
        cache_hit_rate=cache_hit_rate,
        citation_rate=citation_rate,
        cache_backend=container.cache.backend,
        llm=LLMInfo(provider=container.llm.provider, model=container.llm.model, mode=container.llm.mode),
        embedding=EmbeddingInfo(
            provider=container.embedder.provider,
            model=container.embedder.model,
            dim=container.embedder.dim,
        ),
    )
