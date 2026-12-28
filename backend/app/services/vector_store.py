"""向量索引：持久化在 vector_index_entries 表，进程内缓存为 numpy 矩阵做余弦相似度检索。"""

from __future__ import annotations

import threading

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import VectorIndexEntry
from app.services.embedding import BaseEmbedder, l2_normalize


class VectorStore:
    def __init__(self, session_factory: sessionmaker[Session], embedder: BaseEmbedder):
        self._sf = session_factory
        self.embedder = embedder
        self.model_key = embedder.model_key
        self._dim = embedder.dim
        # kb_id -> (stamp, chunk_ids, matrix[n, dim])
        self._cache: dict[int, tuple[tuple[int, int], np.ndarray, np.ndarray]] = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    def _stamp(self, db: Session, kb_id: int) -> tuple[int, int]:
        row = db.execute(
            select(func.count(VectorIndexEntry.id), func.coalesce(func.max(VectorIndexEntry.id), 0))
            .where(VectorIndexEntry.kb_id == kb_id, VectorIndexEntry.model == self.model_key)
        ).one()
        return int(row[0]), int(row[1])

    def _load_matrix(self, db: Session, kb_id: int) -> tuple[np.ndarray, np.ndarray]:
        stamp = self._stamp(db, kb_id)
        with self._lock:
            cached = self._cache.get(kb_id)
            if cached and cached[0] == stamp:
                return cached[1], cached[2]
        rows = db.execute(
            select(VectorIndexEntry.chunk_id, VectorIndexEntry.vector, VectorIndexEntry.dim).where(
                VectorIndexEntry.kb_id == kb_id,
                VectorIndexEntry.model == self.model_key,
            )
        ).all()
        chunk_ids: list[int] = []
        vectors: list[np.ndarray] = []
        for chunk_id, raw, dim in rows:
            if not raw or dim != self._dim:
                continue
            vec = np.frombuffer(raw, dtype=np.float32)
            if vec.shape[0] != self._dim:
                continue
            chunk_ids.append(int(chunk_id))
            vectors.append(vec)
        if vectors:
            ids_arr = np.asarray(chunk_ids, dtype=np.int64)
            matrix = np.stack(vectors).astype(np.float32)
        else:
            ids_arr = np.empty(0, dtype=np.int64)
            matrix = np.empty((0, self._dim), dtype=np.float32)
        with self._lock:
            self._cache[kb_id] = (stamp, ids_arr, matrix)
        return ids_arr, matrix

    def invalidate(self, kb_id: int | None = None) -> None:
        with self._lock:
            if kb_id is None:
                self._cache.clear()
            else:
                self._cache.pop(kb_id, None)

    # ------------------------------------------------------------------
    def upsert(self, db: Session, kb_id: int, chunk_ids: list[int], document_id: int, vectors: list[list[float]]) -> int:
        if not chunk_ids:
            return 0
        entries: list[VectorIndexEntry] = []
        for chunk_id, vector in zip(chunk_ids, vectors):
            norm_vec = l2_normalize([float(v) for v in vector])
            entries.append(
                VectorIndexEntry(
                    chunk_id=chunk_id,
                    document_id=document_id,
                    kb_id=kb_id,
                    model=self.model_key,
                    dim=len(norm_vec),
                    norm=1.0,
                    vector=np.asarray(norm_vec, dtype=np.float32).tobytes(),
                )
            )
        db.add_all(entries)
        self.invalidate(kb_id)
        return len(entries)

    def delete_document(self, db: Session, document_id: int, kb_id: int | None = None) -> None:
        db.execute(delete(VectorIndexEntry).where(VectorIndexEntry.document_id == document_id))
        self.invalidate(kb_id)

    def search(self, db: Session, query_vector: list[float], kb_ids: list[int], top_k: int = 10) -> list[tuple[int, float]]:
        if not kb_ids or top_k <= 0:
            return []
        q = np.asarray(l2_normalize([float(v) for v in query_vector]), dtype=np.float32)
        if q.shape[0] != self._dim:
            return []
        scored: list[tuple[int, float]] = []
        for kb_id in kb_ids:
            chunk_ids, matrix = self._load_matrix(db, kb_id)
            if matrix.shape[0] == 0:
                continue
            sims = matrix @ q
            scored.extend(zip(chunk_ids.tolist(), sims.astype(float).tolist()))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    def stats(self, db: Session) -> dict:
        total = db.scalar(select(func.count(VectorIndexEntry.id))) or 0
        current = db.scalar(
            select(func.count(VectorIndexEntry.id)).where(VectorIndexEntry.model == self.model_key)
        ) or 0
        return {"entries": int(total), "current_model_entries": int(current), "model": self.model_key}
