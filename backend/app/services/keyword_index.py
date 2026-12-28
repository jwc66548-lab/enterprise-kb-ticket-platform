"""关键词召回：基于 BM25 的内存倒排索引（随切片表变化自动重建）。"""

from __future__ import annotations

import math
import threading
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Document, DocumentChunk
from app.services.text import significant_tokens


@dataclass
class _Corpus:
    stamp: tuple[int, int]
    chunk_ids: list[int]
    tfs: list[Counter[str]]
    lengths: list[int]
    df: Counter[str]
    avg_len: float

    @property
    def size(self) -> int:
        return len(self.chunk_ids)


class KeywordIndex:
    def __init__(self, session_factory: sessionmaker[Session], k1: float = 1.5, b: float = 0.75):
        self._sf = session_factory
        self.k1 = k1
        self.b = b
        self._cache: dict[int, _Corpus] = {}
        self._lock = threading.RLock()

    def _stamp(self, db: Session, kb_id: int) -> tuple[int, int]:
        row = db.execute(
            select(func.count(DocumentChunk.id), func.coalesce(func.max(DocumentChunk.id), 0)).where(
                DocumentChunk.kb_id == kb_id
            )
        ).one()
        return int(row[0]), int(row[1])

    def _load(self, db: Session, kb_id: int) -> _Corpus:
        stamp = self._stamp(db, kb_id)
        with self._lock:
            cached = self._cache.get(kb_id)
            if cached and cached.stamp == stamp:
                return cached

        rows = db.execute(
            select(DocumentChunk.id, DocumentChunk.content, DocumentChunk.section, Document.title)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(DocumentChunk.kb_id == kb_id)
        ).all()
        chunk_ids: list[int] = []
        tfs: list[Counter[str]] = []
        lengths: list[int] = []
        df: Counter[str] = Counter()
        for chunk_id, content, section, title in rows:
            tokens = significant_tokens(f"{title} {section} {content}")
            if not tokens:
                continue
            tf = Counter(tokens)
            chunk_ids.append(int(chunk_id))
            tfs.append(tf)
            lengths.append(len(tokens))
            df.update(tf.keys())
        avg_len = (sum(lengths) / len(lengths)) if lengths else 0.0
        corpus = _Corpus(stamp=stamp, chunk_ids=chunk_ids, tfs=tfs, lengths=lengths, df=df, avg_len=avg_len)
        with self._lock:
            self._cache[kb_id] = corpus
        return corpus

    def invalidate(self, kb_id: int | None = None) -> None:
        with self._lock:
            if kb_id is None:
                self._cache.clear()
            else:
                self._cache.pop(kb_id, None)

    def search(self, db: Session, query: str, kb_ids: list[int], top_k: int = 10) -> list[tuple[int, float]]:
        q_tokens = significant_tokens(query)
        if not q_tokens or not kb_ids:
            return []
        results: list[tuple[int, float]] = []
        for kb_id in kb_ids:
            corpus = self._load(db, kb_id)
            if corpus.size == 0:
                continue
            scores: list[float] = []
            for tf, dl in zip(corpus.tfs, corpus.lengths):
                score = 0.0
                for token in q_tokens:
                    freq = tf.get(token, 0)
                    if not freq:
                        continue
                    df = corpus.df.get(token, 0)
                    idf = math.log(1.0 + (corpus.size - df + 0.5) / (df + 0.5))
                    denom = freq + self.k1 * (1 - self.b + self.b * dl / max(corpus.avg_len, 1e-6))
                    score += idf * (freq * (self.k1 + 1) / denom)
                scores.append(score)
            ranked = sorted(zip(corpus.chunk_ids, scores), key=lambda item: item[1], reverse=True)
            results.extend([(cid, s) for cid, s in ranked[:top_k] if s > 0])
        results.sort(key=lambda item: item[1], reverse=True)
        return results[:top_k]
