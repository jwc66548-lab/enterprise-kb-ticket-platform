"""RAG 评测：在内部评测集上统计检索命中率、引用命中率、答案要点覆盖率与响应延迟。"""

from __future__ import annotations

import json
import re
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.schemas.chat import ChatRequest
from app.services.container import Container


@dataclass
class EvalItem:
    id: str
    question: str
    expected_documents: list[str] = field(default_factory=list)
    expected_keywords: list[str] = field(default_factory=list)
    expected_answer_keywords: list[str] = field(default_factory=list)
    should_answer: bool = True


@dataclass
class EvalItemResult:
    id: str
    question: str
    should_answer: bool
    retrieved_docs: list[str]
    cited_docs: list[str]
    retrieval_hit: bool
    mrr: float
    citation_hit: bool
    answer_coverage: float
    no_context: bool
    no_answer_correct: bool | None
    latency_ms: int
    answer_preview: str

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def load_dataset(path: str | Path) -> list[EvalItem]:
    items: list[EvalItem] = []
    with Path(path).open("r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, start=1):
            line = line.strip()
            if not line or line.startswith("//"):
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"评测集第 {line_no} 行不是合法 JSON: {exc}") from exc
            items.append(
                EvalItem(
                    id=str(raw.get("id") or f"q{len(items) + 1}"),
                    question=raw["question"],
                    expected_documents=raw.get("expected_documents") or [],
                    expected_keywords=raw.get("expected_keywords") or [],
                    expected_answer_keywords=raw.get("expected_answer_keywords") or [],
                    should_answer=bool(raw.get("should_answer", True)),
                )
            )
    return items


def _normalize_title(text: str) -> str:
    return re.sub(r"[\s《》「」]+", "", text).lower()


def _doc_matches(doc_title: str, expected_documents: list[str]) -> bool:
    """文档标题匹配：忽略空白与书名号，允许包含关系（如“VPN 与账号安全使用指南”）。"""
    normalized = _normalize_title(doc_title)
    return any(
        _normalize_title(exp) in normalized or normalized in _normalize_title(exp)
        for exp in expected_documents
        if exp
    )


async def evaluate(container: Container, items: list[EvalItem], top_k: int | None = None) -> dict:
    results: list[EvalItemResult] = []
    for item in items:
        started = time.perf_counter()
        resp = await container.rag.aanswer(
            ChatRequest(question=item.question, top_k=top_k, use_cache=False)
        )
        latency_ms = int((time.perf_counter() - started) * 1000)

        retrieved_docs = [c.document_title for c in resp.citations]
        cited = [c for c in resp.citations if c.used]
        cited_docs = [c.document_title for c in cited]
        cited_content = " ".join(c.content for c in cited)

        first_rank = None
        for idx, citation in enumerate(resp.citations, start=1):
            if _doc_matches(citation.document_title, item.expected_documents):
                first_rank = idx
                break

        if item.should_answer:
            retrieval_hit = any(_doc_matches(d, item.expected_documents) for d in retrieved_docs)
            mrr = 1.0 / first_rank if first_rank else 0.0
            doc_cited = any(_doc_matches(d, item.expected_documents) for d in cited_docs)
            keywords_ok = all(kw.lower() in cited_content.lower() for kw in item.expected_keywords)
            citation_hit = bool(doc_cited and keywords_ok)
            if item.expected_answer_keywords:
                answer_coverage = sum(
                    1 for kw in item.expected_answer_keywords if kw.lower() in resp.answer.lower()
                ) / len(item.expected_answer_keywords)
            else:
                answer_coverage = 1.0 if resp.answer and not resp.no_context else 0.0
            no_answer_correct = None
        else:
            retrieval_hit = False
            mrr = 0.0
            citation_hit = False
            answer_coverage = 1.0 if resp.no_context else 0.0
            no_answer_correct = bool(resp.no_context)

        results.append(
            EvalItemResult(
                id=item.id,
                question=item.question,
                should_answer=item.should_answer,
                retrieved_docs=retrieved_docs,
                cited_docs=cited_docs,
                retrieval_hit=retrieval_hit,
                mrr=round(mrr, 4),
                citation_hit=citation_hit,
                answer_coverage=round(answer_coverage, 4),
                no_context=resp.no_context,
                no_answer_correct=no_answer_correct,
                latency_ms=latency_ms,
                answer_preview=resp.answer[:160].replace("\n", " "),
            )
        )

    answerable = [r for r in results if r.should_answer]
    negative = [r for r in results if not r.should_answer]
    latencies = sorted(r.latency_ms for r in results)

    def mean(values: list[float]) -> float:
        return round(statistics.fmean(values), 4) if values else 0.0

    summary = {
        "total": len(results),
        "answerable": len(answerable),
        "negative": len(negative),
        "retrieval_hit_rate": mean([1.0 if r.retrieval_hit else 0.0 for r in answerable]),
        "mrr": mean([r.mrr for r in answerable]),
        "citation_hit_rate": mean([1.0 if r.citation_hit else 0.0 for r in answerable]),
        "answer_keyword_coverage": mean([r.answer_coverage for r in answerable]),
        "no_answer_accuracy": mean([1.0 if r.no_answer_correct else 0.0 for r in negative])
        if negative
        else None,
        "avg_latency_ms": round(statistics.fmean(latencies), 1) if latencies else 0.0,
        "p95_latency_ms": latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))] if latencies else 0,
        "llm_provider": container.llm.provider,
        "llm_model": container.llm.model,
        "embedding_model": container.embedder.model_key,
        "top_k": top_k or container.settings.rerank_top_n,
    }
    return {"summary": summary, "items": [r.to_dict() for r in results]}


def render_markdown(report: dict) -> str:
    summary = report["summary"]
    lines = [
        "# RAG 评测报告",
        "",
        f"- 模型：`{summary['llm_provider']}:{summary['llm_model']}`",
        f"- 向量模型：`{summary['embedding_model']}`",
        f"- 评测样本数：{summary['total']}（可回答 {summary['answerable']} / 拒答 {summary['negative']}）",
        f"- TopK：{summary['top_k']}",
        "",
        "## 汇总指标",
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        f"| 检索命中率 Recall@K | {summary['retrieval_hit_rate']:.2%} |",
        f"| 检索 MRR | {summary['mrr']:.4f} |",
        f"| 引用命中率 CitationHit | {summary['citation_hit_rate']:.2%} |",
        f"| 答案要点覆盖率 | {summary['answer_keyword_coverage']:.2%} |",
        f"| 无答案问题正确拒答率 | {summary['no_answer_accuracy'] if summary['no_answer_accuracy'] is not None else '-'} |",
        f"| 平均响应时间 (ms) | {summary['avg_latency_ms']} |",
        f"| P95 响应时间 (ms) | {summary['p95_latency_ms']} |",
        "",
        "## 逐条结果",
        "",
        "| ID | 问题 | 检索命中 | 引用命中 | 要点覆盖 | 无上下文 | 延迟(ms) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in report["items"]:
        lines.append(
            f"| {item['id']} | {item['question']} | {'✅' if item['retrieval_hit'] else '❌'} | "
            f"{'✅' if item['citation_hit'] else '❌'} | {item['answer_coverage']:.0%} | "
            f"{'是' if item['no_context'] else '否'} | {item['latency_ms']} |"
        )
    lines.append("")
    return "\n".join(lines)
