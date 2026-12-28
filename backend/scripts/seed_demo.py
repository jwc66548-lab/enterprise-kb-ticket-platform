"""手动初始化演示数据：python scripts/seed_demo.py"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.services.container import build_container  # noqa: E402
from app.services.seed import seed_demo  # noqa: E402


def main() -> None:
    settings = get_settings()
    container = build_container(settings)
    try:
        stats = seed_demo(container)
        print("演示数据初始化完成:", stats)
        db = container.session_factory()
        try:
            from app.db.models import Document

            docs = db.query(Document).order_by(Document.id).all()
            print(f"文档共 {len(docs)} 篇:")
            for doc in docs:
                print(f"  - [{doc.status}] {doc.title} ({doc.chunk_count} chunks) kb={doc.kb_id}")
        finally:
            db.close()
    finally:
        container.close()


if __name__ == "__main__":
    main()
