"""演示数据初始化：导入 backend/data/demo_docs 下的 Markdown 文档并生成示例工单。幂等。"""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.logging import get_logger
from app.db.models import Document, KnowledgeBase, Ticket
from app.schemas.ticket import TicketCreate
from app.services.container import Container

logger = get_logger("app.seed")

DEMO_KB_NAME = "企业内部制度与客服知识库"
DEMO_KB_DESCRIPTION = "差旅报销、考勤请假、VPN 账号、退款售后、部署运维等内部制度与客服知识库"

_DEMO_TICKETS = [
    TicketCreate(
        title="客户反馈退款申请超过 7 个工作日仍未到账",
        description="订单号 SO-20250318-0092，客户 3 月 10 日申请退款，客服审核已通过，但至今未到账，请财务协助核实。",
        category="退款售后",
        priority="high",
        assignee="值班客服-1",
    ),
    TicketCreate(
        title="新同事 VPN 连接后无法访问内网 OA",
        description="已按指南安装客户端并连接成功，但访问 OA 提示超时，需要 IT 协助排查路由配置。",
        category="账号与权限",
        priority="medium",
        assignee="值班客服-2",
    ),
]


def seed_demo(container: Container) -> dict:
    """导入演示文档与示例工单；已存在则跳过，返回本次导入统计。"""
    settings = container.settings
    db = container.session_factory()
    stats = {"kb_id": None, "documents_created": 0, "documents_processed": 0, "tickets_created": 0}
    try:
        kb = db.scalar(select(KnowledgeBase).where(KnowledgeBase.name == DEMO_KB_NAME))
        if kb is None:
            kb = KnowledgeBase(name=DEMO_KB_NAME, description=DEMO_KB_DESCRIPTION)
            db.add(kb)
            db.commit()
            db.refresh(kb)
        stats["kb_id"] = kb.id

        docs_dir = settings.demo_docs_dir
        if docs_dir.exists():
            for path in sorted(docs_dir.glob("*.md")):
                exists = db.scalar(
                    select(Document).where(Document.kb_id == kb.id, Document.filename == path.name)
                )
                if exists is not None and exists.status == "ready":
                    continue
                doc, created = container.documents.upload(db, kb.id, path.name, path.read_bytes())
                if created or doc.status in ("queued", "failed"):
                    container.documents.process_document(doc.id)
                    stats["documents_processed"] += 1
                    if created:
                        stats["documents_created"] += 1

        ticket_count = db.scalar(select(func.count(Ticket.id))) or 0
        if ticket_count == 0:
            for payload in _DEMO_TICKETS:
                container.tickets.create_ticket(db, payload, created_by="demo-seed")
                stats["tickets_created"] += 1

        logger.info("演示数据初始化完成", extra=stats)
        return stats
    finally:
        db.close()
