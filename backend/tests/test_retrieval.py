"""混合检索（向量 + BM25 + RRF + Rerank）测试。"""

from __future__ import annotations

from app.services.rerank import HeuristicReranker
from app.services.types import Candidate
from tests.conftest import SAMPLE_MARKDOWN, upload_markdown


def test_hybrid_search_hits_relevant_chunk(client, container, kb_id):
    upload_markdown(client, kb_id, "员工差旅报销管理制度.md", SAMPLE_MARKDOWN)
    db = container.session_factory()
    try:
        hits, latency_ms = container.retriever.timed_search(db, "住宿费报销上限是多少？")
        assert hits, "检索结果不应为空"
        assert latency_ms >= 0
        top = hits[0]
        assert top.document_title == "员工差旅报销管理制度"
        assert "500" in top.content
        assert top.vector_score > 0
        assert top.keyword_score > 0
        assert top.fusion_score > 0
        assert 0 < top.rerank_score <= 1
    finally:
        db.close()


def test_hybrid_search_prefers_exact_amount(client, container, kb_id):
    upload_markdown(client, kb_id, "员工差旅报销管理制度.md", SAMPLE_MARKDOWN)
    db = container.session_factory()
    try:
        hits = container.retriever.search(db, "发票需要多少天内提交？")
        assert hits
        assert any("30 天" in h.content or "30天" in h.content for h in hits[:2])
    finally:
        db.close()


def test_unrelated_query_returns_no_context(client, container, kb_id):
    upload_markdown(client, kb_id, "员工差旅报销管理制度.md", SAMPLE_MARKDOWN)
    db = container.session_factory()
    try:
        hits = container.retriever.search(db, "量子计算机的制冷原理是什么？")
        assert hits == []
    finally:
        db.close()


def test_search_endpoint_returns_score_breakdown(client, uploaded_doc):
    resp = client.post("/api/search", json={"query": "餐补每天多少钱", "top_k": 3})
    assert resp.status_code == 200
    body = resp.json()
    assert body["hits"]
    hit = body["hits"][0]
    assert "100" in hit["content"]
    assert hit["rerank_score"] > 0
    assert "vector_score" in hit and "keyword_score" in hit


def test_reranker_prefers_phrase_match():
    reranker = HeuristicReranker()
    candidates = [
        Candidate(chunk_id=1, document_id=1, document_title="其他制度", section="", content="员工应当遵守公司各项规章制度。", vector_score=0.5, keyword_score=1.0, fusion_score=0.03),
        Candidate(chunk_id=2, document_id=2, document_title="差旅制度", section="住宿费", content="一线城市住宿费上限 500 元，其他城市 350 元。", vector_score=0.4, keyword_score=1.0, fusion_score=0.03),
    ]
    ranked = reranker.rerank("一线城市住宿费上限是多少", candidates, top_n=2)
    assert ranked[0].chunk_id == 2


def test_keyword_index_invalidated_after_delete(client, container, uploaded_doc):
    db = container.session_factory()
    try:
        before = container.keyword_index.search(db, "餐费补贴", [uploaded_doc["kb_id"]], top_k=5)
        assert before
    finally:
        db.close()

    assert client.delete(f"/api/documents/{uploaded_doc['id']}").status_code == 204

    db = container.session_factory()
    try:
        after = container.keyword_index.search(db, "餐费补贴", [uploaded_doc["kb_id"]], top_k=5)
        assert after == []
    finally:
        db.close()
