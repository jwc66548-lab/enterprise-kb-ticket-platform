"""Rerank：对混合召回候选做精排。

默认使用可解释的特征融合精排（无外部依赖、毫秒级）：
    rerank_score = 0.30 * fusion + 0.15 * vector + 0.20 * bm25
                 + 0.20 * query 覆盖率 + 0.10 * 标题/章节命中 + 0.05 * 短语命中
若需要更强效果，可替换为 Cross-Encoder 或 LLM 精排实现（接口保持不变）。
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from app.services.text import normalize_text, significant_tokens
from app.services.types import Candidate


def _minmax(values: list[float]) -> list[float]:
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        return [1.0 if v > 0 else 0.0 for v in values]
    return [(v - lo) / (hi - lo) for v in values]


def _contains_phrase(query: str, content: str) -> bool:
    """检查 query 的核心短语（长度 >= 4 的连续片段）是否原样出现在内容中。"""
    q = re.sub(r"\s+", "", normalize_text(query)).lower()
    c = re.sub(r"\s+", "", normalize_text(content)).lower()
    if len(q) < 4:
        return q in c
    # 取 query 的滑窗片段，命中任意长度 >= 4 的片段即认为短语命中
    for size in (min(len(q), 8), 6, 4):
        if len(q) < size:
            continue
        for start in range(0, len(q) - size + 1):
            if q[start : start + size] in c:
                return True
    return False


class BaseReranker(ABC):
    @abstractmethod
    def rerank(self, query: str, candidates: list[Candidate], top_n: int = 5) -> list[Candidate]:
        ...


class HeuristicReranker(BaseReranker):
    weights = {
        "fusion": 0.30,
        "vector": 0.15,
        "keyword": 0.20,
        "coverage": 0.20,
        "title": 0.10,
        "phrase": 0.05,
    }

    def rerank(self, query: str, candidates: list[Candidate], top_n: int = 5) -> list[Candidate]:
        if not candidates:
            return []
        q_tokens = set(significant_tokens(query))

        fusion_n = _minmax([c.fusion_score for c in candidates])
        vector_n = _minmax([c.vector_score for c in candidates])
        keyword_n = _minmax([c.keyword_score for c in candidates])

        for idx, cand in enumerate(candidates):
            c_tokens = set(significant_tokens(f"{cand.document_title} {cand.section} {cand.content}"))
            title_tokens = set(significant_tokens(f"{cand.document_title} {cand.section}"))

            coverage = len(q_tokens & c_tokens) / max(1, len(q_tokens)) if q_tokens else 0.0
            title_hit = len(q_tokens & title_tokens) / max(1, len(q_tokens)) if q_tokens else 0.0
            phrase = 1.0 if _contains_phrase(query, cand.content) else 0.0

            w = self.weights
            score = (
                w["fusion"] * fusion_n[idx]
                + w["vector"] * vector_n[idx]
                + w["keyword"] * keyword_n[idx]
                + w["coverage"] * coverage
                + w["title"] * min(1.0, title_hit * 2.0)
                + w["phrase"] * phrase
            )
            cand.rerank_score = round(float(score), 6)
            cand.query_coverage = round(float(coverage), 4)

        candidates.sort(key=lambda c: (c.rerank_score, c.fusion_score), reverse=True)
        return candidates[:top_n]
