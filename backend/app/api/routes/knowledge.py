"""知识库、文档上传/解析、检索调试接口。"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Response, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_db
from app.core.exceptions import AppError, NotFoundError
from app.core.logging import get_logger
from app.db.models import Document, KnowledgeBase
from app.schemas.common import SearchRequest
from app.schemas.document import (
    DocumentDetail,
    DocumentListResponse,
    DocumentOut,
    KnowledgeBaseCreate,
    KnowledgeBaseOut,
    KnowledgeBaseUpdate,
    RejectedFile,
    SearchHit,
    SearchResponse,
    UploadResult,
)
from app.services.container import Container

logger = get_logger("app.api.knowledge")
router = APIRouter(tags=["知识库"])


# ---------------------------------------------------------------------------
# 知识库
# ---------------------------------------------------------------------------
@router.get("/kbs", response_model=list[KnowledgeBaseOut])
def list_kbs(db: Session = Depends(get_db), container: Container = Depends(get_container)):
    return [KnowledgeBaseOut(**row) for row in container.documents.list_kbs(db)]


@router.post("/kbs", response_model=KnowledgeBaseOut, status_code=201)
def create_kb(payload: KnowledgeBaseCreate, db: Session = Depends(get_db), container: Container = Depends(get_container)):
    kb = container.documents.create_kb(db, payload.name, payload.description)
    return KnowledgeBaseOut(
        id=kb.id,
        name=kb.name,
        description=kb.description,
        created_at=kb.created_at,
        updated_at=kb.updated_at,
    )


@router.patch("/kbs/{kb_id}", response_model=KnowledgeBaseOut)
def update_kb(
    kb_id: int,
    payload: KnowledgeBaseUpdate,
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    kb = container.documents.update_kb(db, kb_id, payload.name, payload.description)
    stats = container.documents.kb_stats(db, kb_id)
    return KnowledgeBaseOut(
        id=kb.id,
        name=kb.name,
        description=kb.description,
        document_count=stats["document_count"],
        chunk_count=stats["chunk_count"],
        failed_count=stats["by_status"].get("failed", 0),
        created_at=kb.created_at,
        updated_at=kb.updated_at,
    )


@router.delete("/kbs/{kb_id}", status_code=204)
def delete_kb(kb_id: int, db: Session = Depends(get_db), container: Container = Depends(get_container)):
    container.documents.delete_kb(db, kb_id)
    return Response(status_code=204)


@router.get("/kbs/{kb_id}/stats")
def kb_stats(kb_id: int, db: Session = Depends(get_db), container: Container = Depends(get_container)):
    return container.documents.kb_stats(db, kb_id)


# ---------------------------------------------------------------------------
# 文档
# ---------------------------------------------------------------------------
@router.post("/documents/upload", response_model=UploadResult, status_code=201)
async def upload_documents(
    background_tasks: BackgroundTasks,
    kb_id: int = Form(...),
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    """批量上传文档：同步校验并落盘，后台任务完成解析、切片与向量化。"""
    if db.get(KnowledgeBase, kb_id) is None:
        raise NotFoundError("知识库不存在")

    result = UploadResult(kb_id=kb_id)
    for file in files:
        filename = file.filename or "unnamed"
        data = await file.read()
        try:
            doc, need_process = container.documents.upload(db, kb_id, filename, data)
        except AppError as exc:
            result.rejected.append(RejectedFile(filename=filename, reason=exc.message))
            continue
        if need_process:
            background_tasks.add_task(container.documents.process_document, doc.id)
            result.created.append(DocumentOut.model_validate(doc))
        else:
            result.duplicated.append(DocumentOut.model_validate(doc))
    return result


@router.get("/documents", response_model=DocumentListResponse)
def list_documents(
    kb_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    items, total = container.documents.list_documents(db, kb_id=kb_id, status=status, keyword=q, limit=limit, offset=offset)
    return DocumentListResponse(total=total, items=[DocumentOut.model_validate(d) for d in items])


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(document_id: int, db: Session = Depends(get_db), container: Container = Depends(get_container)):
    doc = container.documents.get_document(db, document_id)
    detail = DocumentDetail.model_validate(doc)
    detail.chunks = [c for c in doc.chunks]  # 触发懒加载并填充切片
    return detail


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: int, db: Session = Depends(get_db), container: Container = Depends(get_container)):
    container.documents.delete_document(db, document_id)
    return Response(status_code=204)


@router.post("/documents/{document_id}/reindex", response_model=DocumentOut, status_code=202)
def reindex_document(
    document_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
):
    doc = container.documents.reindex_document(db, document_id)
    background_tasks.add_task(container.documents.process_document, doc.id)
    return DocumentOut.model_validate(doc)


# ---------------------------------------------------------------------------
# 检索调试（仅召回，不调用大模型）
# ---------------------------------------------------------------------------
@router.post("/search", response_model=SearchResponse, tags=["检索"])
def search(payload: SearchRequest, db: Session = Depends(get_db), container: Container = Depends(get_container)):
    hits, latency_ms = container.retriever.timed_search(db, payload.query, kb_ids=payload.kb_ids, top_k=payload.top_k)
    return SearchResponse(
        query=payload.query,
        latency_ms=round(latency_ms, 2),
        hits=[
            SearchHit(
                chunk_id=h.chunk_id,
                document_id=h.document_id,
                document_title=h.document_title,
                section=h.section,
                content=h.content,
                vector_score=round(h.vector_score, 4),
                keyword_score=round(h.keyword_score, 4),
                fusion_score=round(h.fusion_score, 6),
                rerank_score=round(h.rerank_score, 4),
            )
            for h in hits
        ],
    )
