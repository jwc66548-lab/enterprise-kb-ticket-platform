"""检索候选数据结构。"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass
class Candidate:
    chunk_id: int
    document_id: int
    document_title: str
    section: str
    content: str
    page_no: int | None = None
    vector_score: float = 0.0
    keyword_score: float = 0.0
    fusion_score: float = 0.0
    rerank_score: float = 0.0
    query_coverage: float = 0.0
    vector_rank: int | None = None
    keyword_rank: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)
