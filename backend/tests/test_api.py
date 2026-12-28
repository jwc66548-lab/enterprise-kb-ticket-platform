"""API 端到端测试：知识库、上传解析、问答（同步 + SSE）、会话、反馈、指标。"""

from __future__ import annotations

import json

from tests.conftest import SAMPLE_MARKDOWN, upload_markdown


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_parts: list[str] = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_parts.append(line[5:].strip())
        if event_name:
            events.append((event_name, json.loads("\n".join(data_parts))))
    return events


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["cache_backend"] == "memory"
    assert body["llm"]["provider"] == "offline"
    assert body["embedding"]["provider"] == "local"


def test_knowledge_base_crud(client):
    created = client.post("/api/kbs", json={"name": "制度库", "description": "制度文档"})
    assert created.status_code == 201
    kb = created.json()
    assert kb["name"] == "制度库"

    duplicate = client.post("/api/kbs", json={"name": "制度库"})
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "conflict"

    listed = client.get("/api/kbs").json()
    assert any(item["id"] == kb["id"] for item in listed)

    patched = client.patch(f"/api/kbs/{kb['id']}", json={"description": "更新后的描述"})
    assert patched.status_code == 200
    assert patched.json()["description"] == "更新后的描述"

    assert client.delete(f"/api/kbs/{kb['id']}").status_code == 204
    assert client.get(f"/api/kbs/{kb['id']}/stats").status_code == 404


def test_upload_document_and_get_detail(client, kb_id):
    result = upload_markdown(client, kb_id, "员工差旅报销管理制度.md", SAMPLE_MARKDOWN)
    assert len(result["created"]) == 1
    doc_id = result["created"][0]["id"]

    detail = client.get(f"/api/documents/{doc_id}").json()
    assert detail["status"] == "ready"
    assert detail["title"] == "员工差旅报销管理制度"
    assert detail["chunk_count"] == len(detail["chunks"]) > 0
    assert all(chunk["content"].strip() for chunk in detail["chunks"])
    assert any("500" in chunk["content"] for chunk in detail["chunks"])

    listed = client.get("/api/documents", params={"kb_id": kb_id}).json()
    assert listed["total"] == 1

    kb_stats = client.get(f"/api/kbs/{kb_id}/stats").json()
    assert kb_stats["document_count"] == 1
    assert kb_stats["chunk_count"] == detail["chunk_count"]
    assert kb_stats["vector_count"] == detail["chunk_count"]


def test_upload_duplicate_and_rejected(client, kb_id):
    first = upload_markdown(client, kb_id, "员工差旅报销管理制度.md", SAMPLE_MARKDOWN)
    assert len(first["created"]) == 1

    second = upload_markdown(client, kb_id, "员工差旅报销管理制度.md", SAMPLE_MARKDOWN)
    assert second["created"] == []
    assert len(second["duplicated"]) == 1

    resp = client.post(
        "/api/documents/upload",
        data={"kb_id": str(kb_id)},
        files=[("files", ("script.exe", b"MZ\x90\x00", "application/octet-stream"))],
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["created"] == []
    assert len(body["rejected"]) == 1
    assert "不支持的文件类型" in body["rejected"][0]["reason"]

    missing_kb = client.post(
        "/api/documents/upload",
        data={"kb_id": "99999"},
        files=[("files", ("a.md", b"# t\n\ncontent", "text/markdown"))],
    )
    assert missing_kb.status_code == 404


def test_reindex_document(client, uploaded_doc):
    doc_id = uploaded_doc["id"]
    resp = client.post(f"/api/documents/{doc_id}/reindex")
    assert resp.status_code == 202
    detail = client.get(f"/api/documents/{doc_id}").json()
    assert detail["status"] == "ready"
    assert detail["chunk_count"] == uploaded_doc["chunk_count"]


def test_chat_ask_answer_with_citations_and_cache(client, uploaded_doc, kb_id):
    payload = {"question": "住宿费报销上限是多少？", "kb_ids": [kb_id]}
    first = client.post("/api/chat/ask", json=payload)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["citations"], "应返回引用来源"
    used = [c for c in body["citations"] if c["used"]]
    assert used, "应至少有一条被引用的来源"
    assert "500" in used[0]["content"]
    assert "[1]" in body["answer"]
    assert body["cached"] is False
    assert body["conversation_id"] > 0
    assert body["latency_ms"] >= 0

    second = client.post("/api/chat/ask", json=payload).json()
    assert second["cached"] is True
    assert second["answer"] == body["answer"]
    assert second["citations"][0]["chunk_id"] == body["citations"][0]["chunk_id"]


def test_chat_stream_events(client, uploaded_doc, kb_id):
    resp = client.post(
        "/api/chat/stream",
        json={"question": "餐补每天多少钱？", "kb_ids": [kb_id]},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    events = parse_sse(resp.text)
    names = [name for name, _ in events]
    assert names[0] == "meta"
    assert "sources" in names
    assert "delta" in names
    assert names[-1] == "done"

    sources = next(data for name, data in events if name == "sources")
    assert sources["citations"], "sources 事件应包含引用"
    assert "100" in sources["citations"][0]["content"]

    streamed = "".join(data["content"] for name, data in events if name == "delta")
    done = events[-1][1]
    assert done["answer"] == streamed.strip()
    assert done["assistant_message_id"] > 0
    assert done["no_context"] is False


def test_chat_no_context_question(client, uploaded_doc, kb_id):
    body = client.post(
        "/api/chat/ask",
        json={"question": "量子计算机的制冷原理是什么？", "kb_ids": [kb_id], "use_cache": False},
    ).json()
    assert body["no_context"] is True
    assert body["citations"] == []
    assert "暂未找到" in body["answer"]


def test_chat_unknown_conversation_returns_error_event(client, uploaded_doc, kb_id):
    resp = client.post(
        "/api/chat/stream",
        json={"question": "住宿费标准", "kb_ids": [kb_id], "conversation_id": 999999},
    )
    events = parse_sse(resp.text)
    assert events[0][0] == "error"
    assert events[0][1]["code"] == "not_found"


def test_conversation_history_and_feedback(client, uploaded_doc, kb_id):
    first = client.post(
        "/api/chat/ask",
        json={"question": "住宿费报销上限是多少？", "kb_ids": [kb_id]},
    ).json()
    conv_id = first["conversation_id"]

    follow_up = client.post(
        "/api/chat/ask",
        json={"question": "发票需要多少天内提交？", "kb_ids": [kb_id], "conversation_id": conv_id},
    ).json()
    assert follow_up["conversation_id"] == conv_id

    detail = client.get(f"/api/conversations/{conv_id}").json()
    roles = [m["role"] for m in detail["messages"]]
    assert roles == ["user", "assistant", "user", "assistant"]
    assert detail["message_count"] >= 4
    assert detail["messages"][1]["citations"]

    feedback = client.patch(f"/api/messages/{first['assistant_message_id']}/feedback", json={"feedback": "helpful"})
    assert feedback.status_code == 200
    assert feedback.json()["feedback"] == "helpful"

    listed = client.get("/api/conversations").json()
    assert any(c["id"] == conv_id for c in listed)

    assert client.delete(f"/api/conversations/{conv_id}").status_code == 204
    assert client.get(f"/api/conversations/{conv_id}").status_code == 404


def test_validation_error_shape(client, kb_id):
    resp = client.post("/api/chat/ask", json={"question": ""})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_metrics_overview(client, uploaded_doc, kb_id):
    client.post("/api/chat/ask", json={"question": "餐补每天多少钱？", "kb_ids": [kb_id]})
    overview = client.get("/api/metrics/overview").json()
    assert overview["knowledge_bases"] == 1
    assert overview["documents_total"] == 1
    assert overview["documents_ready"] == 1
    assert overview["chunks_total"] == uploaded_doc["chunk_count"]
    assert overview["vectors_total"] == uploaded_doc["chunk_count"]
    assert overview["conversations_total"] >= 1
    assert overview["citation_rate"] > 0
    assert overview["avg_latency_ms"] >= 0
    assert overview["llm"]["mode"] == "offline"
