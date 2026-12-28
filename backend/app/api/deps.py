"""FastAPI 依赖：容器、数据库会话。"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.services.container import Container


def get_container(request: Request) -> Container:
    return request.app.state.container


def get_db(container: Container = Depends(get_container)) -> Iterator[Session]:
    db = container.session_factory()
    try:
        yield db
    finally:
        db.close()
