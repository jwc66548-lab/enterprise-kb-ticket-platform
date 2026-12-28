"""评测链路测试：确保离线模式下评测脚本可运行且指标计算正确。"""

from __future__ import annotations

import asyncio

from app.services.evaluation import EvalItem, evaluate, render_markdown
from tests.conftest import SAMPLE_MARKDOWN, upload_markdown


def test_evaluate_offline_pipeline(client, container, kb_id):
    upload_markdown(client, kb_id, "员工差旅报销管理制度.md", SAMPLE_MARKDOWN)

    items = [
        EvalItem(
            id="e1",
            question="住宿费报销上限是多少？",
            expected_documents=["员工差旅报销管理制度"],
            expected_keywords=["500", "350"],
            expected_answer_keywords=["500"],
        ),
        EvalItem(
            id="e2",
            question="发票需要多少天内提交？",
            expected_documents=["员工差旅报销管理制度"],
            expected_keywords=["30"],
            expected_answer_keywords=["30"],
        ),
        EvalItem(id="e3", question="量子计算机的制冷原理是什么？", should_answer=False),
    ]

    report = asyncio.run(evaluate(container, items, top_k=3))
    summary = report["summary"]
    assert summary["total"] == 3
    assert summary["answerable"] == 2
    assert summary["negative"] == 1
    assert summary["retrieval_hit_rate"] == 1.0
    assert summary["citation_hit_rate"] == 1.0
    assert summary["mrr"] == 1.0
    assert summary["answer_keyword_coverage"] >= 0.5
    assert summary["no_answer_accuracy"] == 1.0

    by_id = {row["id"]: row for row in report["items"]}
    assert by_id["e1"]["citation_hit"] is True
    assert by_id["e3"]["no_context"] is True

    markdown = render_markdown(report)
    assert "RAG 评测报告" in markdown
    assert "e1" in markdown
