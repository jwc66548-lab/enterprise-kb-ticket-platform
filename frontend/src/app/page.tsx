"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { BarRow, Badge, Spinner, StatCard } from "@/components/ui";
import { api } from "@/lib/api";
import { TICKET_PRIORITY_LABELS, TICKET_STATUS_LABELS } from "@/lib/format";
import type { MetricsOverview } from "@/lib/types";

const STATUS_TONES: Record<string, string> = {
  open: "warn",
  in_progress: "info",
  pending: "neutral",
  resolved: "success",
  closed: "neutral",
};

export default function DashboardPage() {
  const [overview, setOverview] = useState<MetricsOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setOverview(await api.overview());
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载概览数据失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1 className="page-title">平台概览</h1>
          <p className="page-desc">文档入库、RAG 问答与工单流转的实时运行指标</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-ghost" onClick={() => void load()} disabled={loading}>
            {loading ? <Spinner /> : "↻"} 刷新数据
          </button>
          <Link href="/chat" className="btn btn-primary">
            开始问答 →
          </Link>
        </div>
      </div>

      {error ? (
        <div className="alert alert-danger row between">
          <span>{error}</span>
          <button type="button" className="btn btn-sm btn-ghost" onClick={() => void load()}>
            重试
          </button>
        </div>
      ) : null}

      {loading && !overview ? (
        <div className="grid-2">
          {Array.from({ length: 8 }).map((_, index) => (
            <div className="stat-card" key={index}>
              <div className="skeleton" style={{ width: "50%" }} />
              <div className="skeleton" style={{ height: 26, width: "70%" }} />
              <div className="skeleton" style={{ width: "40%" }} />
            </div>
          ))}
        </div>
      ) : null}

      {overview ? (
        <>
          <div className="stat-grid">
            <StatCard
              label="📚 知识库 / 文档"
              value={`${overview.knowledge_bases} / ${overview.documents_total}`}
              hint={`已就绪 ${overview.documents_ready} 篇${overview.documents_failed ? ` · 失败 ${overview.documents_failed} 篇` : ""}`}
            />
            <StatCard label="🧩 知识片段" value={overview.chunks_total} hint="文档切片后的可检索单元" />
            <StatCard label="🧭 向量索引" value={overview.vectors_total} hint={`${overview.embedding.provider} · ${overview.embedding.dim} 维`} />
            <StatCard label="💬 问答会话" value={overview.conversations_total} hint={`累计 ${overview.messages_total} 条消息`} />
            <StatCard
              label="⚡ 平均响应时间"
              value={overview.avg_latency_ms ? overview.avg_latency_ms.toFixed(0) : "—"}
              unit={overview.avg_latency_ms ? "ms" : undefined}
              hint={overview.p95_latency_ms ? `P95 ${overview.p95_latency_ms.toFixed(0)} ms` : "暂无问答记录"}
            />
            <StatCard
              label="🔗 引用覆盖率"
              value={`${(overview.citation_rate * 100).toFixed(0)}`}
              unit="%"
              hint="带可溯源引用的回答占比"
            />
            <StatCard
              label="🗄️ 缓存命中率"
              value={`${(overview.cache_hit_rate * 100).toFixed(0)}`}
              unit="%"
              hint={`缓存后端：${overview.cache_backend}`}
            />
            <StatCard
              label="🎫 工单总数"
              value={overview.tickets_total}
              hint={`待处理 ${overview.tickets_by_status.open ?? 0} · 处理中 ${overview.tickets_by_status.in_progress ?? 0}`}
            />
          </div>

          <div className="grid-2">
            <div className="card">
              <div className="card-head">
                <div>
                  <h2 className="card-title">工单状态分布</h2>
                  <div className="card-sub">来自工单协同模块的实时统计</div>
                </div>
                <Link href="/tickets" className="btn btn-sm btn-ghost">
                  查看工单 →
                </Link>
              </div>
              <div className="card-body">
                {overview.tickets_total === 0 ? (
                  <div className="muted">暂无工单数据</div>
                ) : (
                  <>
                    {Object.entries(overview.tickets_by_status).map(([status, count]) => (
                      <BarRow
                        key={status}
                        label={TICKET_STATUS_LABELS[status] ?? status}
                        count={count}
                        total={overview.tickets_total}
                        tone={STATUS_TONES[status] ?? ""}
                      />
                    ))}
                    <div className="divider" />
                    {Object.entries(overview.tickets_by_priority)
                      .filter(([, count]) => count > 0)
                      .map(([priority, count]) => (
                        <div key={priority} className="row" style={{ marginRight: 8 }}>
                          <Badge tone={priority === "urgent" ? "danger" : priority === "high" ? "warn" : priority === "low" ? "neutral" : "info"}>
                            {TICKET_PRIORITY_LABELS[priority] ?? priority}优先级
                          </Badge>
                          <span className="muted">{count} 个</span>
                        </div>
                      ))}
                  </>
                )}
              </div>
            </div>

            <div className="card">
              <div className="card-head">
                <div>
                  <h2 className="card-title">系统运行信息</h2>
                  <div className="card-sub">当前生效的模型、向量与缓存配置</div>
                </div>
                <Badge tone={overview.llm.mode === "offline" ? "warn" : "success"} dot>
                  {overview.llm.mode === "offline" ? "离线演示模式" : "在线模型"}
                </Badge>
              </div>
              <div className="card-body">
                <div className="kv-list">
                  <div className="kv-row">
                    <span className="kv-key">大模型</span>
                    <span className="kv-val">
                      {overview.llm.provider} · {overview.llm.model}
                    </span>
                  </div>
                  <div className="kv-row">
                    <span className="kv-key">向量模型</span>
                    <span className="kv-val">
                      {overview.embedding.provider} · {overview.embedding.model}（{overview.embedding.dim} 维）
                    </span>
                  </div>
                  <div className="kv-row">
                    <span className="kv-key">缓存后端</span>
                    <span className="kv-val">{overview.cache_backend === "redis" ? "Redis" : "进程内内存"}</span>
                  </div>
                  <div className="kv-row">
                    <span className="kv-key">检索策略</span>
                    <span className="kv-val">向量召回 + BM25 关键词召回 + RRF 融合 + Rerank</span>
                  </div>
                </div>
                <div className="divider" />
                <div className="row wrap">
                  <Link href="/knowledge" className="btn btn-subtle btn-sm">
                    上传 / 管理文档
                  </Link>
                  <Link href="/chat" className="btn btn-subtle btn-sm">
                    开始智能问答
                  </Link>
                  <Link href="/tickets" className="btn btn-subtle btn-sm">
                    处理客服工单
                  </Link>
                </div>
              </div>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <div>
                <h2 className="card-title">使用路径</h2>
                <div className="card-sub">从知识入库到工单闭环的四步流程</div>
              </div>
            </div>
            <div className="card-body">
              <div className="stat-grid">
                {[
                  { step: "01", title: "上传文档", desc: "PDF / Word / Markdown 自动解析、切片与向量化", href: "/knowledge", action: "去知识库" },
                  { step: "02", title: "智能问答", desc: "混合检索 + 流式回答，每条结论附带引用来源", href: "/chat", action: "去提问" },
                  { step: "03", title: "引用溯源", desc: "点击 [编号] 查看命中的原文片段与打分明细", href: "/chat", action: "看引用" },
                  { step: "04", title: "转人工工单", desc: "一键把未解决的问题转成工单，进入处理流转", href: "/tickets", action: "去工单" },
                ].map((item) => (
                  <div className="stat-card" key={item.step} style={{ boxShadow: "none" }}>
                    <div className="row between">
                      <span className="badge badge-violet">{item.step}</span>
                      <Link href={item.href} className="btn btn-sm btn-ghost">
                        {item.action}
                      </Link>
                    </div>
                    <div className="stat-value" style={{ fontSize: 17 }}>
                      {item.title}
                    </div>
                    <div className="stat-hint">{item.desc}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
