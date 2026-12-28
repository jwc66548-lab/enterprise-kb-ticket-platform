"""混合检索：向量召回 + 关键词(BM25)召回 → RRF 融合 → Rerank 精排。"""

from __future__ import annotations

import time

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.models import Document, DocumentChunk, KnowledgeBase
from app.services.embedding import BaseEmbedder
from app.services.keyword_index import KeywordIndex
from app.services.rerank import BaseReranker
from app.services.types import Candidate
from app.services.vector_store import VectorStore


class HybridRetriever:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        embedder: BaseEmbedder,
        vector_store: VectorStore,
        keyword_index: KeywordIndex,
        reranker: BaseReranker,
        settings: Settings,
    ):
        self._sf = session_factory
        self.embedder = embedder
        self.vector_store = vector_store
        self.keyword_index = keyword_index
        self.reranker = reranker
        self.settings = settings

    # ------------------------------------------------------------------
    def resolve_kb_ids(self, db: Session, kb_ids: list[int] | None) -> list[int]:
        if kb_ids:
            return list(dict.fromkeys(int(k) for k in kb_ids))
        return [int(k) for k in db.scalars(select(KnowledgeBase.id).order_by(KnowledgeBase.id)).all()]

    def _is_relevant(self, candidates: list[Candidate]) -> bool:
        """相关性门控：避免对完全无关的问题强行作答（降低幻觉）。

        满足任一条件即认为与知识库相关：
        1) 精排候选的 query 词元覆盖率 >= min_query_coverage（词面强相关）；
        2) 向量相似度 >= min_vector_score（语义相关，阈值随向量模型调整）。
        """
        if not candidates:
            return False
        top_coverage = max(c.query_coverage for c in candidates)
        top_vector = max(c.vector_score for c in candidates)
        return top_coverage >= self.settings.min_query_coverage or top_vector >= self.settings.min_vector_score

    # ------------------------------------------------------------------
    def search(
        self,
        db: Session,
        query: str,
        kb_ids: list[int] | None = None,
        top_k: int | None = None,
    ) -> list[Candidate]:
        """返回按 rerank_score 降序的精排候选；无相关内容时返回空列表。"""
        query = (query or "").strip()
        if not query:
            return []
        kb_ids = self.resolve_kb_ids(db, kb_ids)
        if not kb_ids:
            return []

        top_k = max(1, min(int(top_k or self.settings.rerank_top_n), 20))

        # 1) 双路召回
        query_vector = self.embedder.embed_query(query)
        vector_hits = self.vector_store.search(db, query_vector, kb_ids, top_k=self.settings.vector_top_k)
        keyword_hits = self.keyword_index.search(db, query, kb_ids, top_k=self.settings.keyword_top_k)
        if not vector_hits and not keyword_hits:
            return []

        # 2) RRF 融合
        rrf_k = self.settings.rrf_k
        fusion_scores: dict[int, float] = {}
        ranks: dict[int, dict[str, int]] = {}
        for rank, (chunk_id, _score) in enumerate(
            sorted(vector_hits, key=lambda item: item[1], reverse=True), start=1
        ):
            fusion_scores[chunk_id] = fusion_scores.get(chunk_id, 0.0) + 1.0 / (rrf_k + rank)
            ranks.setdefault(chunk_id, {})["vector_rank"] = rank
        for rank, (chunk_id, _score) in enumerate(
            sorted(keyword_hits, key=lambda item: item[1], reverse=True), start=1
        ):
            fusion_scores[chunk_id] = fusion_scores.get(chunk_id, 0.0) + 1.0 / (rrf_k + rank)
            ranks.setdefault(chunk_id, {})["keyword_rank"] = rank

        vector_score_map = dict(vector_hits)
        keyword_score_map = dict(keyword_hits)

        # 3) 回表加载切片正文与文档标题
        rows = db.execute(
            select(DocumentChunk, Document.title)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(DocumentChunk.id.in_(list(fusion_scores.keys())))
        ).all()

        candidates: list[Candidate] = []
        for chunk, doc_title in rows:
            rank_info = ranks.get(chunk.id, {})
            candidates.append(
                Candidate(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    document_title=doc_title,
                    section=chunk.section or "",
                    page_no=chunk.page_no,
                    content=chunk.content,
                    vector_score=float(vector_score_map.get(chunk.id, 0.0)),
                    keyword_score=float(keyword_score_map.get(chunk.id, 0.0)),
                    fusion_score=float(fusion_scores.get(chunk.id, 0.0)),
                    vector_rank=rank_info.get("vector_rank"),
                    keyword_rank=rank_info.get("keyword_rank"),
                )
            )

        if not candidates:
            return []

        # 4) 精排（先对全部候选排序，用于计算覆盖率并做相关性判断）
        ranked = self.reranker.rerank(query, candidates, top_n=len(candidates))
        if not self._is_relevant(ranked):
            return []

        # 5) 过滤低分候选并取 TopN
        filtered = [c for c in ranked if c.rerank_score >= self.settings.min_rerank_score]
        return (filtered or ranked)[:top_k]

    def timed_search(self, db: Session, query: str, kb_ids: list[int] | None = None, top_k: int | None = None):
        started = time.perf_counter()
        hits = self.search(db, query, kb_ids=kb_ids, top_k=top_k)
        return hits, (time.perf_counter() - started) * 1000
