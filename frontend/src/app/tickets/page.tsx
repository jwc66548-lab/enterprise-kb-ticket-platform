"use client";

import { useCallback, useEffect, useState } from "react";

import Modal from "@/components/Modal";
import { useToast } from "@/components/Toast";
import { Badge, EmptyState, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import {
  TICKET_CATEGORIES,
  TICKET_PRIORITY_LABELS,
  TICKET_STATUS_LABELS,
  formatDateTime,
  formatRelative,
  priorityTone,
  statusTone,
} from "@/lib/format";
import type { SimilarTicket, TicketDetail, TicketItem, TicketPriority, TicketStats, TicketStatus } from "@/lib/types";

const STATUS_ORDER: TicketStatus[] = ["open", "in_progress", "pending", "resolved", "closed"];

const TRANSITIONS: Record<TicketStatus, { status: TicketStatus; label: string; primary?: boolean }[]> = {
  open: [
    { status: "in_progress", label: "开始处理", primary: true },
    { status: "resolved", label: "标记已解决" },
    { status: "closed", label: "关闭工单" },
  ],
  in_progress: [
    { status: "resolved", label: "标记已解决", primary: true },
    { status: "pending", label: "等待客户回复" },
    { status: "closed", label: "关闭工单" },
  ],
  pending: [
    { status: "in_progress", label: "继续处理", primary: true },
    { status: "resolved", label: "标记已解决" },
    { status: "closed", label: "关闭工单" },
  ],
  resolved: [
    { status: "closed", label: "关闭工单", primary: true },
    { status: "open", label: "重新打开" },
  ],
  closed: [{ status: "open", label: "重新打开", primary: true }],
};

const ASSIGNEES = ["值班客服-1", "值班客服-2", "值班客服-3", "客服主管"];

interface CreateForm {
  title: string;
  description: string;
  category: string;
  priority: TicketPriority;
}

const EMPTY_FORM: CreateForm = { title: "", description: "", category: "其他", priority: "medium" };

export default function TicketsPage() {
  const toast = useToast();

  const [tickets, setTickets] = useState<TicketItem[]>([]);
  const [total, setTotal] = useState(0);
  const [stats, setStats] = useState<TicketStats | null>(null);
  const [loading, setLoading] = useState(true);

  const [filterStatus, setFilterStatus] = useState<string>("");
  const [filterPriority, setFilterPriority] = useState<string>("");
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");

  const [detail, setDetail] = useState<TicketDetail | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [transitionNote, setTransitionNote] = useState("");
  const [transitionBusy, setTransitionBusy] = useState(false);
  const [editPriority, setEditPriority] = useState<string>("medium");
  const [editAssignee, setEditAssignee] = useState<string>("");
  const [savingEdit, setSavingEdit] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState<CreateForm>(EMPTY_FORM);
  const [creating, setCreating] = useState(false);
  const [similar, setSimilar] = useState<SimilarTicket[]>([]);

  const loadTickets = useCallback(async () => {
    setLoading(true);
    try {
      const [list, ticketStats] = await Promise.all([
        api.listTickets({
          status: filterStatus || undefined,
          priority: filterPriority || undefined,
          q: keyword.trim() || undefined,
          limit: 100,
        }),
        api.ticketStats(),
      ]);
      setTickets(list.items);
      setTotal(list.total);
      setStats(ticketStats);
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "加载工单失败", "error");
    } finally {
      setLoading(false);
    }
  }, [filterStatus, filterPriority, keyword, toast]);

  useEffect(() => {
    void loadTickets();
  }, [loadTickets]);

  const openTicket = useCallback(
    async (ticketId: number) => {
      setDetailOpen(true);
      setDetailLoading(true);
      setDetail(null);
      try {
        const data = await api.getTicket(ticketId);
        setDetail(data);
        setEditPriority(data.priority);
        setEditAssignee(data.assignee ?? "");
        setTransitionNote("");
      } catch (err) {
        toast.show(err instanceof Error ? err.message : "加载工单详情失败", "error");
        setDetailOpen(false);
      } finally {
        setDetailLoading(false);
      }
    },
    [toast],
  );

  // 支持从问答页面跳转过来时自动打开对应工单
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const highlight = params.get("highlight");
    if (highlight && /^\d+$/.test(highlight)) {
      void openTicket(Number(highlight));
      window.history.replaceState({}, "", "/tickets");
    }
  }, [openTicket]);

  // 新建工单时提示相似工单，减少重复处理
  useEffect(() => {
    if (!createOpen) return;
    const text = `${form.title} ${form.description}`.trim();
    if (text.length < 6) {
      setSimilar([]);
      return;
    }
    const timer = setTimeout(() => {
      api
        .similarTickets(text)
        .then(setSimilar)
        .catch(() => setSimilar([]));
    }, 450);
    return () => clearTimeout(timer);
  }, [createOpen, form.title, form.description]);

  async function handleCreate() {
    const title = form.title.trim();
    if (!title || creating) return;
    setCreating(true);
    try {
      const ticket = await api.createTicket({
        title,
        description: form.description.trim(),
        category: form.category,
        priority: form.priority,
      });
      toast.show(`工单 ${ticket.code} 已创建`, "success");
      setCreateOpen(false);
      setForm(EMPTY_FORM);
      setSimilar([]);
      await loadTickets();
      void openTicket(ticket.id);
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "创建工单失败", "error");
    } finally {
      setCreating(false);
    }
  }

  async function handleTransition(ticket: TicketDetail, status: TicketStatus) {
    if (transitionBusy) return;
    setTransitionBusy(true);
    try {
      const updated = await api.transitionTicket(ticket.id, {
        status,
        actor: "客服工作台",
        note: transitionNote.trim(),
      });
      setDetail(updated);
      setTransitionNote("");
      toast.show(`工单 ${updated.code} 已更新为「${TICKET_STATUS_LABELS[updated.status]}」`, "success");
      await loadTickets();
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "状态流转失败", "error");
    } finally {
      setTransitionBusy(false);
    }
  }

  async function handleSaveEdit(ticket: TicketDetail) {
    if (savingEdit) return;
    setSavingEdit(true);
    try {
      await api.updateTicket(ticket.id, { priority: editPriority, assignee: editAssignee || null });
      const updated = await api.getTicket(ticket.id);
      setDetail(updated);
      toast.show("工单信息已更新", "success");
      await loadTickets();
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "更新工单失败", "error");
    } finally {
      setSavingEdit(false);
    }
  }

  function openCreateModal() {
    setForm(EMPTY_FORM);
    setSimilar([]);
    setCreateOpen(true);
  }

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1 className="page-title">工单协同</h1>
          <p className="page-desc">承接智能问答转来的人工问题，支持状态流转、分配处理人与全流程时间线</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-ghost" onClick={() => void loadTickets()} disabled={loading}>
            {loading ? <Spinner /> : "↻"} 刷新
          </button>
          <button type="button" className="btn btn-primary" onClick={openCreateModal}>
            ＋ 新建工单
          </button>
        </div>
      </div>

      <div className="card card-body" style={{ padding: "14px 16px" }}>
        <div className="ticket-toolbar">
          <div className="status-tabs">
            <button type="button" className={`tab ${filterStatus === "" ? "active" : ""}`} onClick={() => setFilterStatus("")}>
              全部 <span className="tab-count">{stats?.total ?? 0}</span>
            </button>
            {STATUS_ORDER.map((status) => (
              <button
                key={status}
                type="button"
                className={`tab ${filterStatus === status ? "active" : ""}`}
                onClick={() => setFilterStatus(status)}
              >
                {TICKET_STATUS_LABELS[status]} <span className="tab-count">{stats?.by_status[status] ?? 0}</span>
              </button>
            ))}
          </div>
          <div className="filters">
            <select className="select" value={filterPriority} onChange={(event) => setFilterPriority(event.target.value)}>
              <option value="">全部优先级</option>
              {Object.entries(TICKET_PRIORITY_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}优先级
                </option>
              ))}
            </select>
            <input
              className="input"
              placeholder="搜索标题 / 编号 / 描述"
              value={keywordInput}
              onChange={(event) => setKeywordInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") setKeyword(keywordInput);
              }}
            />
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setKeyword(keywordInput)}>
              搜索
            </button>
            {keyword ? (
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={() => {
                  setKeyword("");
                  setKeywordInput("");
                }}
              >
                清除
              </button>
            ) : null}
          </div>
        </div>
      </div>

      <div className="card">
        <div className="table-wrap">
          {loading && tickets.length === 0 ? (
            <div className="card-body">
              <div className="skeleton" />
              <div className="skeleton" style={{ marginTop: 10 }} />
            </div>
          ) : tickets.length === 0 ? (
            <EmptyState
              icon="🎫"
              title="暂无符合条件的工单"
              desc="可以在智能问答页面点击「转工单」，或点击右上角「新建工单」手动创建"
            />
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>工单</th>
                  <th>状态</th>
                  <th>优先级</th>
                  <th>分类</th>
                  <th>处理人</th>
                  <th>更新时间</th>
                </tr>
              </thead>
              <tbody>
                {tickets.map((ticket) => (
                  <tr key={ticket.id} className="clickable" onClick={() => void openTicket(ticket.id)}>
                    <td>
                      <div className="cell-title">{ticket.title}</div>
                      <div className="cell-sub mono">
                        {ticket.code}
                        {ticket.created_by === "ai-assistant" ? " · 来自智能问答" : ""}
                      </div>
                    </td>
                    <td>
                      <Badge tone={statusTone(ticket.status)} dot>
                        {TICKET_STATUS_LABELS[ticket.status] ?? ticket.status}
                      </Badge>
                    </td>
                    <td>
                      <Badge tone={priorityTone(ticket.priority)}>
                        {TICKET_PRIORITY_LABELS[ticket.priority] ?? ticket.priority}
                      </Badge>
                    </td>
                    <td>{ticket.category}</td>
                    <td>{ticket.assignee ?? <span className="muted">未分配</span>}</td>
                    <td title={ticket.updated_at}>{formatRelative(ticket.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        {total > tickets.length ? (
          <div className="card-body muted" style={{ paddingTop: 0, fontSize: 12.5 }}>
            共 {total} 条，当前展示前 {tickets.length} 条
          </div>
        ) : null}
      </div>

      {/* 工单详情 */}
      <Modal
        open={detailOpen}
        title={detail ? `${detail.code} · ${detail.title}` : "工单详情"}
        onClose={() => {
          setDetailOpen(false);
          setDetail(null);
        }}
        wide
      >
        {detailLoading || !detail ? (
          <div className="skeleton" style={{ height: 140 }} />
        ) : (
          <>
            <div className="row wrap">
              <Badge tone={statusTone(detail.status)} dot>
                {TICKET_STATUS_LABELS[detail.status] ?? detail.status}
              </Badge>
              <Badge tone={priorityTone(detail.priority)}>
                {TICKET_PRIORITY_LABELS[detail.priority] ?? detail.priority}优先级
              </Badge>
              <Badge tone="neutral">{detail.category}</Badge>
              {detail.created_by === "ai-assistant" ? <Badge tone="violet">来自智能问答</Badge> : null}
            </div>

            <div className="meta-grid">
              <div className="meta-item">
                <div className="meta-label">处理人</div>
                <div className="meta-value">{detail.assignee ?? "未分配"}</div>
              </div>
              <div className="meta-item">
                <div className="meta-label">创建时间</div>
                <div className="meta-value">{formatDateTime(detail.created_at)}</div>
              </div>
              <div className="meta-item">
                <div className="meta-label">最近更新</div>
                <div className="meta-value">{formatDateTime(detail.updated_at)}</div>
              </div>
              <div className="meta-item">
                <div className="meta-label">解决时间</div>
                <div className="meta-value">{detail.resolved_at ? formatDateTime(detail.resolved_at) : "-"}</div>
              </div>
              {detail.conversation_id ? (
                <div className="meta-item">
                  <div className="meta-label">来源会话</div>
                  <div className="meta-value">#{detail.conversation_id}</div>
                </div>
              ) : null}
            </div>

            <div>
              <div className="field-label" style={{ marginBottom: 6 }}>
                问题描述
              </div>
              <div className="desc-box">{detail.description || "（无描述）"}</div>
            </div>

            <div className="action-panel">
              <div className="field-label">状态流转</div>
              <div className="transition-buttons">
                {(TRANSITIONS[detail.status as TicketStatus] ?? []).map((item) => (
                  <button
                    key={item.status}
                    type="button"
                    className={`btn btn-sm ${item.primary ? "btn-primary" : "btn-ghost"}`}
                    disabled={transitionBusy}
                    onClick={() => void handleTransition(detail, item.status)}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
              <input
                className="input"
                placeholder="填写处理备注（可选），例如：已电话联系客户并确认退款方案"
                value={transitionNote}
                onChange={(event) => setTransitionNote(event.target.value)}
              />
            </div>

            <div className="action-panel">
              <div className="field-label">调整优先级 / 处理人</div>
              <div className="form-row">
                <select className="select" value={editPriority} onChange={(event) => setEditPriority(event.target.value)}>
                  {Object.entries(TICKET_PRIORITY_LABELS).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}优先级
                    </option>
                  ))}
                </select>
                <select className="select" value={editAssignee} onChange={(event) => setEditAssignee(event.target.value)}>
                  <option value="">未分配</option>
                  {ASSIGNEES.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <button
                  type="button"
                  className="btn btn-sm btn-subtle"
                  disabled={savingEdit}
                  onClick={() => void handleSaveEdit(detail)}
                >
                  {savingEdit ? "保存中…" : "保存修改"}
                </button>
              </div>
            </div>

            <div>
              <div className="field-label" style={{ marginBottom: 10 }}>
                处理时间线（{detail.events.length}）
              </div>
              <div className="timeline">
                {detail.events.map((event) => (
                  <div className="timeline-item" key={event.id}>
                    <div className="timeline-dot" />
                    <div className="timeline-content">
                      <div className="timeline-note">{event.note || event.action}</div>
                      <div className="timeline-meta">
                        {event.actor} · {formatDateTime(event.created_at)} · {event.action}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </>
        )}
      </Modal>

      {/* 新建工单 */}
      <Modal
        open={createOpen}
        title="新建工单"
        onClose={() => setCreateOpen(false)}
        footer={
          <>
            <button type="button" className="btn btn-ghost" onClick={() => setCreateOpen(false)}>
              取消
            </button>
            <button type="button" className="btn btn-primary" disabled={creating || !form.title.trim()} onClick={() => void handleCreate()}>
              {creating ? "创建中…" : "创建工单"}
            </button>
          </>
        }
      >
        <div className="field">
          <label className="field-label">标题</label>
          <input
            className="input"
            value={form.title}
            onChange={(event) => setForm((prev) => ({ ...prev, title: event.target.value }))}
            placeholder="用一句话描述问题，例如：客户退款审核通过后超过 7 个工作日未到账"
            autoFocus
          />
        </div>
        <div className="field">
          <label className="field-label">问题描述</label>
          <textarea
            className="textarea"
            rows={4}
            value={form.description}
            onChange={(event) => setForm((prev) => ({ ...prev, description: event.target.value }))}
            placeholder="补充现象、订单号、复现步骤等信息，便于快速定位"
          />
        </div>
        <div className="form-row">
          <div className="field">
            <label className="field-label">分类</label>
            <select
              className="select"
              value={form.category}
              onChange={(event) => setForm((prev) => ({ ...prev, category: event.target.value }))}
            >
              {TICKET_CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {category}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label className="field-label">优先级</label>
            <select
              className="select"
              value={form.priority}
              onChange={(event) => setForm((prev) => ({ ...prev, priority: event.target.value as TicketPriority }))}
            >
              {Object.entries(TICKET_PRIORITY_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        </div>
        {similar.length > 0 ? (
          <div className="alert alert-warn">
            <div style={{ fontWeight: 600, marginBottom: 4 }}>发现相似的进行中工单，建议优先跟进已有工单：</div>
            {similar.map((item) => (
              <div key={item.id}>
                · <span className="mono">{item.code}</span> {item.title}（{TICKET_STATUS_LABELS[item.status] ?? item.status}，相似度{" "}
                {Math.round(item.similarity * 100)}%）
              </div>
            ))}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
