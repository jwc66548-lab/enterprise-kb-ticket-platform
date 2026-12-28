"""pytest 公共夹具：独立临时 SQLite + 离线模型 + 内存缓存。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.container import Container  # noqa: E402

SAMPLE_MARKDOWN = """# 员工差旅报销管理制度

## 住宿费标准

- 一线城市（北京、上海、广州、深圳）：每人每晚上限 500 元。
- 其他城市：每人每晚上限 350 元。

## 餐费补贴

出差期间按每人每天 100 元的标准发放餐补，无需提供发票。

## 报销流程

1. 在 OA 系统提交报销单。
2. 直属主管审批，财务复核后 5 个工作日内打款。

## 发票要求

发票需在费用实际发生后 30 天内提交，超期发票财务将不予受理。
"""


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        env="test",
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        redis_url=None,
        llm_provider="offline",
        embedding_provider="local",
        local_embedding_dim=256,
        seed_demo=False,
        log_json=False,
        log_level="WARNING",
        use_answer_cache=True,
        chunk_size=200,
        chunk_overlap=30,
    )


@pytest.fixture()
def client(settings: Settings):
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def container(client: TestClient) -> Container:
    return client.app.state.container


@pytest.fixture()
def kb_id(client: TestClient) -> int:
    resp = client.post("/api/kbs", json={"name": "测试知识库", "description": "pytest 知识库"})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def upload_markdown(client: TestClient, kb_id: int, filename: str, content: str) -> dict:
    resp = client.post(
        "/api/documents/upload",
        data={"kb_id": str(kb_id)},
        files=[("files", (filename, content.encode("utf-8"), "text/markdown"))],
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.fixture()
def uploaded_doc(client: TestClient, kb_id: int) -> dict:
    result = upload_markdown(client, kb_id, "员工差旅报销管理制度.md", SAMPLE_MARKDOWN)
    doc_id = result["created"][0]["id"]
    detail = client.get(f"/api/documents/{doc_id}").json()
    assert detail["status"] == "ready", detail
    return detail
