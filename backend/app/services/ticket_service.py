"""工单服务：创建（手动 / 从问答消息转工单）、状态机流转、事件时间线、相似工单提示。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker, selectinload

from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationError
from app.db.models import Message, Ticket, TicketEvent, utcnow
from app.schemas.ticket import (
    TICKET_CATEGORIES,
    TICKET_PRIORITIES,
    TICKET_STATUSES,
    TicketCreate,
    TicketFromMessage,
    TicketTransition,
    TicketUpdate,
)
from app.services.text import significant_tokens

# 状态机：当前状态 -> 允许流转到的状态
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "open": {"in_progress", "resolved", "closed"},
    "in_progress": {"pending", "resolved", "closed"},
    "pending": {"in_progress", "resolved", "closed"},
    "resolved": {"closed", "open"},
    "closed": {"open"},
}

STATUS_LABELS = {
    "open": "待处理",
    "in_progress": "处理中",
    "pending": "待客户回复",
    "resolved": "已解决",
    "closed": "已关闭",
}

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("退款售后", ("退款", "退货", "换货", "售后", "退款申请")),
    ("账号与权限", ("vpn", "账号", "密码", "登录", "权限", "sso", "锁屏", "门禁")),
    ("费用报销", ("报销", "发票", "差旅", "住宿", "餐补", "交通费", "打款")),
    ("人事考勤", ("请假", "年假", "病假", "事假", "考勤", "打卡", "入职", "离职", "婚假", "产假")),
    ("技术故障", ("502", "503", "报错", "故障", "超时", "崩溃", "宕机", "无法访问", "连不上", "打不开")),
    ("产品使用", ("功能", "配置", "部署", "使用", "导入", "导出", "安装")),
]

URGENT_KEYWORDS = ("紧急", "宕机", "无法登录", "全部中断", "数据丢失", "生产故障", "客户投诉", "崩溃")
HIGH_KEYWORDS = ("无法", "失败", "报错", "阻塞", "退款", "投诉", "超时", "502", "故障", "连不上", "急")
LOW_KEYWORDS = ("咨询", "了解", "请问", "建议", "优化")


def guess_category(text: str) -> str:
    lowered = text.lower()
    for category, keywords in CATEGORY_RULES:
        if any(k in lowered for k in keywords):
            return category
    return "其他"


def guess_priority(text: str) -> str:
    lowered = text.lower()
    if any(k in lowered for k in URGENT_KEYWORDS):
        return "urgent"
    if any(k in lowered for k in HIGH_KEYWORDS):
        return "high"
    if any(k in lowered for k in LOW_KEYWORDS):
        return "low"
    return "medium"


class TicketService:
    def __init__(self, session_factory: sessionmaker[Session], settings: Settings):
        self._sf = session_factory
        self.settings = settings

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def list_tickets(
        self,
        db: Session,
        status: str | None = None,
        priority: str | None = None,
        category: str | None = None,
        keyword: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Ticket], int]:
        stmt = select(Ticket)
        if status:
            stmt = stmt.where(Ticket.status == status)
        if priority:
            stmt = stmt.where(Ticket.priority == priority)
        if category:
            stmt = stmt.where(Ticket.category == category)
        if keyword:
            like = f"%{keyword.strip()}%"
            stmt = stmt.where(or_(Ticket.title.like(like), Ticket.description.like(like), Ticket.code.like(like)))
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        order_by = Ticket.updated_at.desc()
        items = db.scalars(stmt.order_by(order_by, Ticket.id.desc()).limit(limit).offset(offset)).all()
        return list(items), int(total)

    def get_ticket(self, db: Session, ticket_id: int) -> Ticket:
        ticket = db.scalar(
            select(Ticket).options(selectinload(Ticket.events)).where(Ticket.id == ticket_id)
        )
        if ticket is None:
            raise NotFoundError("工单不存在")
        return ticket

    def stats(self, db: Session) -> dict:
        status_rows = db.execute(select(Ticket.status, func.count(Ticket.id)).group_by(Ticket.status)).all()
        priority_rows = db.execute(select(Ticket.priority, func.count(Ticket.id)).group_by(Ticket.priority)).all()
        by_status = {s: 0 for s in TICKET_STATUSES}
        by_status.update({str(k): int(v) for k, v in status_rows})
        by_priority = {p: 0 for p in TICKET_PRIORITIES}
        by_priority.update({str(k): int(v) for k, v in priority_rows})
        return {"total": sum(by_status.values()), "by_status": by_status, "by_priority": by_priority}

    # ------------------------------------------------------------------
    # 创建 / 更新
    # ------------------------------------------------------------------
    def _next_code(self, db: Session) -> str:
        prefix = f"TK-{datetime.utcnow().strftime('%Y%m%d')}-"
        count = db.scalar(select(func.count(Ticket.id)).where(Ticket.code.like(f"{prefix}%"))) or 0
        for seq in range(int(count) + 1, int(count) + 1000):
            code = f"{prefix}{seq:04d}"
            if not db.scalar(select(Ticket.id).where(Ticket.code == code)):
                return code
        raise ValidationError("工单编号生成失败")

    def _pick_assignee(self, db: Session, priority: str) -> str | None:
        if not self.settings.ticket_assignees:
            return None
        # 按当前工单数轮询分配；紧急工单优先给第一位（值班主客服）
        if priority == "urgent":
            return self.settings.ticket_assignees[0]
        total = db.scalar(select(func.count(Ticket.id))) or 0
        return self.settings.ticket_assignees[int(total) % len(self.settings.ticket_assignees)]

    def create_ticket(self, db: Session, payload: TicketCreate, created_by: str = "agent") -> Ticket:
        title = payload.title.strip()
        if not title:
            raise ValidationError("工单标题不能为空")
        if payload.category not in TICKET_CATEGORIES:
            payload.category = guess_category(f"{title} {payload.description}")
        assignee = payload.assignee or self._pick_assignee(db, payload.priority)

        ticket = Ticket(
            code=self._next_code(db),
            title=title[:255],
            description=payload.description.strip(),
            category=payload.category,
            priority=payload.priority,
            status="open",
            assignee=assignee,
            kb_id=payload.kb_id,
            conversation_id=payload.conversation_id,
            created_by=created_by,
        )
        db.add(ticket)
        db.flush()
        db.add(
            TicketEvent(
                ticket_id=ticket.id,
                action="created",
                actor=created_by,
                note=f"创建工单，自动分类为「{ticket.category}」，优先级 {ticket.priority}",
            )
        )
        db.commit()
        db.refresh(ticket)
        return ticket

    def create_from_message(self, db: Session, payload: TicketFromMessage) -> Ticket:
        """把一次 AI 问答（助手消息）升级为人工工单，自动带出问题、AI 回答与引用来源。"""
        message = db.get(Message, payload.message_id)
        if message is None:
            raise NotFoundError("消息不存在")
        if message.role != "assistant":
            raise ValidationError("只能从助手回答创建工单")
        question = db.scalar(
            select(Message)
            .where(Message.conversation_id == message.conversation_id, Message.id < message.id, Message.role == "user")
            .order_by(Message.id.desc())
            .limit(1)
        )
        question_text = question.content.strip() if question else "用户问题"
        combined = f"{question_text} {message.content}"

        citations = message.citations or []
        sources = "\n".join(
            f"- 《{c.get('document_title', '')}》{(' - ' + c.get('section', '')) if c.get('section') else ''}"
            for c in citations
            if c.get("used")
        )
        description_parts = [
            f"【用户问题】\n{question_text}",
            f"【AI 回答】\n{message.content}",
        ]
        if sources:
            description_parts.append(f"【已参考的知识库来源】\n{sources}")
        if message.conversation_id:
            description_parts.append(f"（来源于会话 #{message.conversation_id}）")

        title = (payload.title or question_text).strip().replace("\n", " ")[:80]
        category = payload.category or guess_category(combined)
        priority = payload.priority or guess_priority(combined)

        ticket = Ticket(
            code=self._next_code(db),
            title=title or "问答转工单",
            description="\n\n".join(description_parts),
            category=category,
            priority=priority,
            status="open",
            assignee=self._pick_assignee(db, priority),
            conversation_id=message.conversation_id,
            message_id=message.id,
            created_by="ai-assistant",
        )
        db.add(ticket)
        db.flush()
        db.add(
            TicketEvent(
                ticket_id=ticket.id,
                action="created",
                actor="ai-assistant",
                note=f"由智能问答转工单（消息 #{message.id}），自动分类为「{category}」",
            )
        )
        db.commit()
        db.refresh(ticket)
        return ticket

    def update_ticket(self, db: Session, ticket_id: int, payload: TicketUpdate) -> Ticket:
        ticket = self.get_ticket(db, ticket_id)
        changes: list[str] = []
        if payload.title is not None and payload.title.strip() and payload.title.strip() != ticket.title:
            ticket.title = payload.title.strip()[:255]
            changes.append("标题")
        if payload.description is not None and payload.description != ticket.description:
            ticket.description = payload.description
            changes.append("描述")
        if payload.category is not None and payload.category != ticket.category:
            ticket.category = payload.category
            changes.append(f"分类→{payload.category}")
        if payload.priority is not None and payload.priority != ticket.priority:
            ticket.priority = payload.priority
            changes.append(f"优先级→{payload.priority}")
        if payload.assignee is not None and payload.assignee != ticket.assignee:
            ticket.assignee = payload.assignee or None
            changes.append(f"处理人→{payload.assignee or '未分配'}")
        if changes:
            ticket.updated_at = utcnow()
            db.add(
                TicketEvent(
                    ticket_id=ticket.id,
                    action="updated",
                    actor="agent",
                    note="更新了" + "、".join(changes),
                )
            )
            db.commit()
            db.refresh(ticket)
        return ticket

    # ------------------------------------------------------------------
    # 状态流转
    # ------------------------------------------------------------------
    def transition(self, db: Session, ticket_id: int, payload: TicketTransition) -> Ticket:
        ticket = self.get_ticket(db, ticket_id)
        target = payload.status
        if target not in TICKET_STATUSES:
            raise ValidationError(f"未知的工单状态: {target}")
        if target == ticket.status:
            raise ValidationError(f"工单已处于「{STATUS_LABELS[ticket.status]}」状态")
        if target not in ALLOWED_TRANSITIONS[ticket.status]:
            raise ValidationError(
                f"不允许从「{STATUS_LABELS[ticket.status]}」流转到「{STATUS_LABELS[target]}」"
            )

        previous = ticket.status
        ticket.status = target
        ticket.updated_at = utcnow()
        if target == "resolved":
            ticket.resolved_at = utcnow()
        elif target == "open":
            ticket.resolved_at = None
            if ticket.assignee is None:
                ticket.assignee = self._pick_assignee(db, ticket.priority)

        note = payload.note.strip() or f"{STATUS_LABELS[previous]} → {STATUS_LABELS[target]}"
        db.add(TicketEvent(ticket_id=ticket.id, action="transition", actor=payload.actor or "agent", note=note))
        db.commit()
        db.refresh(ticket)
        return self.get_ticket(db, ticket.id)

    # ------------------------------------------------------------------
    # 相似工单（创建前防重复提示）
    # ------------------------------------------------------------------
    def find_similar(self, db: Session, text: str, limit: int = 3, threshold: float = 0.3) -> list[dict]:
        q_tokens = set(significant_tokens(text))
        if not q_tokens:
            return []
        open_tickets = db.scalars(
            select(Ticket).where(Ticket.status.in_(["open", "in_progress", "pending"])).order_by(Ticket.id.desc()).limit(200)
        ).all()
        scored: list[tuple[float, Ticket]] = []
        for ticket in open_tickets:
            t_tokens = set(significant_tokens(f"{ticket.title} {ticket.description}"))
            if not t_tokens:
                continue
            similarity = len(q_tokens & t_tokens) / max(1, len(q_tokens | t_tokens))
            if similarity >= threshold:
                scored.append((similarity, ticket))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            {
                "id": t.id,
                "code": t.code,
                "title": t.title,
                "status": t.status,
                "similarity": round(sim, 3),
            }
            for sim, t in scored[:limit]
        ]
