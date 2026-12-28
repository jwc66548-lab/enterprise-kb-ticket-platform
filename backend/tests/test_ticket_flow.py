"""工单测试：分类/优先级规则、手动创建、问答转工单、状态机流转、相似工单。"""

from __future__ import annotations

import pytest

from app.services.ticket_service import ALLOWED_TRANSITIONS, guess_category, guess_priority


def test_guess_category_and_priority():
    assert guess_category("VPN 无法连接内网") == "账号与权限"
    assert guess_category("差旅报销发票怎么开") == "费用报销"
    assert guess_category("年假怎么申请") == "人事考勤"
    assert guess_category("客户要求退款") == "退款售后"
    assert guess_category("接口返回 502 报错") == "技术故障"
    assert guess_category("今天天气不错") == "其他"

    assert guess_priority("生产环境宕机，紧急处理") == "urgent"
    assert guess_priority("接口一直报错超时") == "high"
    assert guess_priority("想咨询一下功能使用建议") == "low"
    assert guess_priority("帮忙看下这个文档") == "medium"


def test_create_ticket_and_transitions(client):
    created = client.post(
        "/api/tickets",
        json={
            "title": "新同事 VPN 无法登录",
            "description": "连接成功但访问 OA 超时，需要 IT 排查",
            "category": "账号与权限",
            "priority": "high",
        },
    )
    assert created.status_code == 201
    ticket = created.json()
    ticket_id = ticket["id"]
    assert ticket["code"].startswith("TK-")
    assert ticket["status"] == "open"
    assert ticket["assignee"]

    # open -> in_progress
    res = client.post(f"/api/tickets/{ticket_id}/transition", json={"status": "in_progress", "actor": "客服-小李", "note": "开始排查"})
    assert res.status_code == 200
    assert res.json()["status"] == "in_progress"
    assert len(res.json()["events"]) == 2

    # in_progress -> resolved，记录 resolved_at
    res = client.post(f"/api/tickets/{ticket_id}/transition", json={"status": "resolved", "actor": "客服-小李"})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "resolved"
    assert body["resolved_at"] is not None

    # resolved -> in_progress 不允许
    invalid = client.post(f"/api/tickets/{ticket_id}/transition", json={"status": "in_progress"})
    assert invalid.status_code == 422
    assert "不允许" in invalid.json()["error"]["message"]

    # resolved -> open 重新打开，清空 resolved_at
    reopened = client.post(f"/api/tickets/{ticket_id}/transition", json={"status": "open", "note": "问题复现，重新打开"})
    assert reopened.status_code == 200
    assert reopened.json()["resolved_at"] is None

    # 相同状态流转被拒绝
    same = client.post(f"/api/tickets/{ticket_id}/transition", json={"status": "open"})
    assert same.status_code == 422

    detail = client.get(f"/api/tickets/{ticket_id}").json()
    assert [e["action"] for e in detail["events"]][0] == "created"
    assert len(detail["events"]) >= 4


def test_state_machine_all_targets_defined():
    valid_statuses = {"open", "in_progress", "pending", "resolved", "closed"}
    assert set(ALLOWED_TRANSITIONS.keys()) == valid_statuses
    for source, targets in ALLOWED_TRANSITIONS.items():
        assert targets <= valid_statuses
        assert source not in targets


def test_ticket_from_message(client, uploaded_doc, kb_id):
    chat = client.post(
        "/api/chat/ask",
        json={"question": "客户退款超过 7 个工作日还没到账怎么处理？", "kb_ids": [kb_id]},
    ).json()

    resp = client.post("/api/tickets/from-message", json={"message_id": chat["assistant_message_id"]})
    assert resp.status_code == 201, resp.text
    ticket = resp.json()
    assert ticket["code"].startswith("TK-")
    assert ticket["conversation_id"] == chat["conversation_id"]
    assert ticket["message_id"] == chat["assistant_message_id"]
    assert "【用户问题】" in ticket["description"]
    assert "【AI 回答】" in ticket["description"]
    assert ticket["created_by"] == "ai-assistant"

    detail = client.get(f"/api/tickets/{ticket['id']}").json()
    assert detail["events"][0]["action"] == "created"
    assert "由智能问答转工单" in detail["events"][0]["note"]

    # 只能从助手消息转工单
    wrong = client.post("/api/tickets/from-message", json={"message_id": chat["user_message_id"]})
    assert wrong.status_code == 422


def test_ticket_list_filter_update_and_similar(client):
    t1 = client.post("/api/tickets", json={"title": "客户申请退款未到账", "description": "退款审核通过 8 天仍未到账", "category": "退款售后", "priority": "high"}).json()
    t2 = client.post("/api/tickets", json={"title": "年假申请流程咨询", "description": "想了解年假申请审批流程", "category": "人事考勤", "priority": "low"}).json()

    listed = client.get("/api/tickets", params={"status": "open"}).json()
    assert listed["total"] == 2

    filtered = client.get("/api/tickets", params={"category": "退款售后"}).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["id"] == t1["id"]

    searched = client.get("/api/tickets", params={"q": "年假"}).json()
    assert searched["total"] == 1
    assert searched["items"][0]["id"] == t2["id"]

    patched = client.patch(f"/api/tickets/{t1['id']}", json={"priority": "urgent", "assignee": "客服主管"}).json()
    assert patched["priority"] == "urgent"
    assert patched["assignee"] == "客服主管"

    similar = client.get("/api/tickets/similar", params={"text": "客户退款审核通过仍未到账怎么办"}).json()
    assert similar
    assert similar[0]["code"] == t1["code"]

    stats = client.get("/api/tickets/stats").json()
    assert stats["total"] == 2
    assert stats["by_status"]["open"] == 2
    assert stats["by_priority"]["urgent"] == 1


def test_ticket_not_found(client):
    assert client.get("/api/tickets/123456").status_code == 404
    resp = client.post("/api/tickets/123456/transition", json={"status": "closed"})
    assert resp.status_code == 404
