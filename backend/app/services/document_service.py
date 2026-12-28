"""文档服务：知识库管理、多格式上传校验、解析 → 切片 → 向量化 → 入库 的完整流水线。"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.db.models import Document, DocumentChunk, KnowledgeBase, VectorIndexEntry, utcnow
from app.services.embedding import BaseEmbedder
from app.services.keyword_index import KeywordIndex
from app.services.parsers import parse_document
from app.services.splitter import build_chunk_drafts
from app.services.text import estimate_tokens
from app.services.vector_store import VectorStore

logger = get_logger("app.documents")


class DocumentService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        embedder: BaseEmbedder,
        vector_store: VectorStore,
        keyword_index: KeywordIndex,
        settings: Settings,
    ):
        self._sf = session_factory
        self.embedder = embedder
        self.vector_store = vector_store
        self.keyword_index = keyword_index
        self.settings = settings

    # ------------------------------------------------------------------
    # 知识库
    # ------------------------------------------------------------------
    def list_kbs(self, db: Session) -> list[dict]:
        rows = db.execute(
            select(
                KnowledgeBase,
                func.count(Document.id),
                func.coalesce(func.sum(Document.chunk_count), 0),
                func.coalesce(func.sum(case((Document.status == "failed", 1), else_=0)), 0),
            )
            .outerjoin(Document, Document.kb_id == KnowledgeBase.id)
            .group_by(KnowledgeBase.id)
            .order_by(KnowledgeBase.id)
        ).all()
        result: list[dict] = []
        for kb, doc_count, chunk_count, failed_count in rows:
            result.append(
                {
                    "id": kb.id,
                    "name": kb.name,
                    "description": kb.description,
                    "document_count": int(doc_count or 0),
                    "chunk_count": int(chunk_count or 0),
                    "failed_count": int(failed_count or 0),
                    "created_at": kb.created_at,
                    "updated_at": kb.updated_at,
                }
            )
        return result

    def create_kb(self, db: Session, name: str, description: str = "") -> KnowledgeBase:
        name = name.strip()
        if not name:
            raise ValidationError("知识库名称不能为空")
        if db.scalar(select(KnowledgeBase).where(KnowledgeBase.name == name)):
            raise ConflictError(f"知识库「{name}」已存在")
        kb = KnowledgeBase(name=name, description=description.strip())
        db.add(kb)
        db.commit()
        db.refresh(kb)
        return kb

    def update_kb(self, db: Session, kb_id: int, name: str | None, description: str | None) -> KnowledgeBase:
        kb = self._get_kb(db, kb_id)
        if name is not None and name.strip() and name.strip() != kb.name:
            if db.scalar(select(KnowledgeBase).where(KnowledgeBase.name == name.strip(), KnowledgeBase.id != kb_id)):
                raise ConflictError(f"知识库「{name.strip()}」已存在")
            kb.name = name.strip()
        if description is not None:
            kb.description = description.strip()
        kb.updated_at = utcnow()
        db.commit()
        db.refresh(kb)
        return kb

    def delete_kb(self, db: Session, kb_id: int) -> None:
        kb = self._get_kb(db, kb_id)
        docs = db.scalars(select(Document).where(Document.kb_id == kb_id)).all()
        for doc in docs:
            self._remove_file(doc.file_path)
        db.delete(kb)
        db.commit()
        self.vector_store.invalidate(kb_id)
        self.keyword_index.invalidate(kb_id)

    def _get_kb(self, db: Session, kb_id: int) -> KnowledgeBase:
        kb = db.get(KnowledgeBase, kb_id)
        if kb is None:
            raise NotFoundError("知识库不存在")
        return kb

    # ------------------------------------------------------------------
    # 上传
    # ------------------------------------------------------------------
    def upload(self, db: Session, kb_id: int, filename: str, data: bytes) -> tuple[Document, bool]:
        """校验并保存文件，返回 (Document, 是否需要处理)。相同内容在同一知识库内自动去重。"""
        self._get_kb(db, kb_id)
        safe_name = Path(filename).name or "unnamed"
        suffix = Path(safe_name).suffix.lower()
        if suffix not in self.settings.allowed_extensions:
            raise ValidationError(f"不支持的文件类型 {suffix or '(无后缀)'}，仅支持 {', '.join(self.settings.allowed_extensions)}")
        if not data:
            raise ValidationError("文件内容为空")
        max_bytes = self.settings.max_upload_mb * 1024 * 1024
        if len(data) > max_bytes:
            raise ValidationError(f"文件超过 {self.settings.max_upload_mb}MB 上限")

        sha256 = hashlib.sha256(data).hexdigest()
        existing = db.scalar(
            select(Document)
            .where(Document.kb_id == kb_id, Document.sha256 == sha256)
            .order_by(Document.id.desc())
        )
        if existing is not None and existing.status != "failed":
            return existing, False

        stored_path = self.settings.upload_dir / str(kb_id) / f"{sha256[:12]}-{uuid.uuid4().hex[:8]}{suffix}"
        stored_path.parent.mkdir(parents=True, exist_ok=True)
        stored_path.write_bytes(data)

        if existing is not None:
            # 复用之前失败的记录重新处理
            existing.status = "queued"
            existing.error_message = None
            existing.file_path = str(stored_path)
            existing.size_bytes = len(data)
            existing.updated_at = utcnow()
            db.commit()
            db.refresh(existing)
            return existing, True

        doc = Document(
            kb_id=kb_id,
            title=Path(safe_name).stem,
            filename=safe_name,
            file_type=suffix.lstrip("."),
            size_bytes=len(data),
            sha256=sha256,
            file_path=str(stored_path),
            status="queued",
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        return doc, True

    # ------------------------------------------------------------------
    # 解析 → 切片 → 向量化
    # ------------------------------------------------------------------
    def process_document(self, document_id: int) -> None:
        """后台任务：解析、切片、向量化并写入索引。幂等，可重复执行（重建索引）。"""
        db = self._sf()
        kb_id: int | None = None
        try:
            doc = db.get(Document, document_id)
            if doc is None:
                logger.warning("待处理文档不存在: %s", document_id)
                return
            kb_id = doc.kb_id
            doc.status = "processing"
            doc.error_message = None
            db.commit()

            path = Path(doc.file_path)
            if not path.exists():
                raise ValidationError("源文件不存在，可能已被清理，请重新上传")

            parsed = parse_document(path, doc.filename, fallback_title=doc.title)
            drafts = build_chunk_drafts(
                parsed.title, parsed.sections, self.settings.chunk_size, self.settings.chunk_overlap
            )
            if not drafts:
                raise ValidationError("文档解析后没有可用文本内容（可能是扫描件 PDF 或空文件）")

            # 重建索引时清理旧切片与旧向量
            db.execute(delete(VectorIndexEntry).where(VectorIndexEntry.document_id == doc.id))
            db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
            db.flush()

            chunks = [
                DocumentChunk(
                    document_id=doc.id,
                    kb_id=doc.kb_id,
                    chunk_index=i,
                    section=d.section,
                    page_no=d.page_no,
                    content=d.content,
                    char_start=d.char_start,
                    char_end=d.char_end,
                    token_count=estimate_tokens(d.content),
                )
                for i, d in enumerate(drafts)
            ]
            db.add_all(chunks)
            db.flush()

            # 向量化文本 = 文档标题 + 章节路径 + 正文，提升召回准确率
            texts = []
            for chunk in chunks:
                prefix = f"{doc.title} > {chunk.section}" if chunk.section and chunk.section != doc.title else doc.title
                texts.append(f"{prefix}\n{chunk.content}")
            vectors = self.embedder.embed_documents(texts)
            self.vector_store.upsert(db, doc.kb_id, [c.id for c in chunks], doc.id, vectors)

            if parsed.title:
                doc.title = parsed.title[:255]
            doc.chunk_count = len(chunks)
            doc.status = "ready"
            doc.error_message = None
            doc.updated_at = utcnow()
            db.commit()
            logger.info(
                "文档处理完成",
                extra={"document_id": doc.id, "chunks": len(chunks), "embedder": self.embedder.model_key},
            )
        except Exception as exc:  # 处理失败记录原因，便于前端重试
            db.rollback()
            message = str(exc)[:500] or exc.__class__.__name__
            logger.exception("文档处理失败 document_id=%s: %s", document_id, message)
            doc = db.get(Document, document_id)
            if doc is not None:
                doc.status = "failed"
                doc.error_message = message
                doc.updated_at = utcnow()
                db.commit()
        finally:
            if kb_id is not None:
                self.vector_store.invalidate(kb_id)
                self.keyword_index.invalidate(kb_id)
            db.close()

    # ------------------------------------------------------------------
    # 查询 / 删除 / 重建
    # ------------------------------------------------------------------
    def list_documents(
        self,
        db: Session,
        kb_id: int | None = None,
        status: str | None = None,
        keyword: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[Document], int]:
        stmt = select(Document)
        if kb_id is not None:
            stmt = stmt.where(Document.kb_id == kb_id)
        if status:
            stmt = stmt.where(Document.status == status)
        if keyword:
            like = f"%{keyword.strip()}%"
            stmt = stmt.where(or_(Document.title.like(like), Document.filename.like(like)))
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        items = db.scalars(stmt.order_by(Document.id.desc()).limit(limit).offset(offset)).all()
        return list(items), int(total)

    def get_document(self, db: Session, document_id: int) -> Document:
        doc = db.get(Document, document_id)
        if doc is None:
            raise NotFoundError("文档不存在")
        return doc

    def delete_document(self, db: Session, document_id: int) -> None:
        doc = self.get_document(db, document_id)
        kb_id = doc.kb_id
        file_path = doc.file_path
        db.execute(delete(VectorIndexEntry).where(VectorIndexEntry.document_id == document_id))
        db.delete(doc)
        db.commit()
        self._remove_file(file_path)
        self.vector_store.invalidate(kb_id)
        self.keyword_index.invalidate(kb_id)

    def reindex_document(self, db: Session, document_id: int) -> Document:
        doc = self.get_document(db, document_id)
        doc.status = "queued"
        doc.error_message = None
        doc.updated_at = utcnow()
        db.commit()
        db.refresh(doc)
        return doc

    def kb_stats(self, db: Session, kb_id: int) -> dict:
        self._get_kb(db, kb_id)
        rows = db.execute(
            select(Document.status, func.count(Document.id)).where(Document.kb_id == kb_id).group_by(Document.status)
        ).all()
        by_status = {status: int(count) for status, count in rows}
        chunk_count = db.scalar(
            select(func.count(DocumentChunk.id)).where(DocumentChunk.kb_id == kb_id)
        ) or 0
        vector_count = db.scalar(
            select(func.count(VectorIndexEntry.id)).where(
                VectorIndexEntry.kb_id == kb_id, VectorIndexEntry.model == self.vector_store.model_key
            )
        ) or 0
        return {
            "kb_id": kb_id,
            "by_status": by_status,
            "document_count": sum(by_status.values()),
            "chunk_count": int(chunk_count),
            "vector_count": int(vector_count),
        }

    @staticmethod
    def _remove_file(file_path: str) -> None:
        if not file_path:
            return
        try:
            path = Path(file_path)
            if path.exists():
                path.unlink()
        except OSError as exc:  # 文件清理失败不影响主流程
            logger.warning("删除文件失败 %s: %s", file_path, exc)
