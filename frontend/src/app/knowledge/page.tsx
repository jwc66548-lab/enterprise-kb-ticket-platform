"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import Modal from "@/components/Modal";
import { useToast } from "@/components/Toast";
import { Badge, EmptyState, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { DOCUMENT_STATUS_LABELS, formatBytes, formatRelative, statusTone } from "@/lib/format";
import type { DocumentDetail, DocumentItem, KnowledgeBase } from "@/lib/types";

export default function KnowledgePage() {
  const toast = useToast();
  const [kbs, setKbs] = useState<KnowledgeBase[]>([]);
  const [selectedKbId, setSelectedKbId] = useState<number | null>(null);
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [dragActive, setDragActive] = useState(false);

  const [kbModalOpen, setKbModalOpen] = useState(false);
  const [kbName, setKbName] = useState("");
  const [kbDesc, setKbDesc] = useState("");
  const [savingKb, setSavingKb] = useState(false);

  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadKbs = useCallback(
    async (preferId?: number | null) => {
      try {
        const list = await api.listKbs();
        setKbs(list);
        setSelectedKbId((current) => {
          const target = preferId ?? current;
          if (target && list.some((kb) => kb.id === target)) return target;
          return list[0]?.id ?? null;
        });
      } catch (err) {
        toast.show(err instanceof Error ? err.message : "加载知识库失败", "error");
      } finally {
        setLoading(false);
      }
    },
    [toast],
  );

  const loadDocs = useCallback(
    async (kbId: number | null) => {
      if (!kbId) {
        setDocs([]);
        return;
      }
      setLoadingDocs(true);
      try {
        const res = await api.listDocuments(kbId);
        setDocs(res.items);
      } catch (err) {
        toast.show(err instanceof Error ? err.message : "加载文档列表失败", "error");
      } finally {
        setLoadingDocs(false);
      }
    },
    [toast],
  );

  useEffect(() => {
    void loadKbs();
  }, [loadKbs]);

  useEffect(() => {
    void loadDocs(selectedKbId);
  }, [selectedKbId, loadDocs]);

  // 有文档处于排队 / 处理中时自动轮询刷新
  useEffect(() => {
    const pending = docs.some((doc) => doc.status === "queued" || doc.status === "processing");
    if (!pending) return;
    const timer = setTimeout(() => {
      void loadDocs(selectedKbId);
      void loadKbs(selectedKbId);
    }, 1500);
    return () => clearTimeout(timer);
  }, [docs, selectedKbId, loadDocs, loadKbs]);

  const selectedKb = kbs.find((kb) => kb.id === selectedKbId) ?? null;
  const processing = docs.some((doc) => doc.status === "queued" || doc.status === "processing");

  async function handleFiles(files: File[]) {
    if (!selectedKbId || files.length === 0 || uploading) return;
    setUploading(true);
    try {
      const result = await api.uploadDocuments(selectedKbId, files);
      const parts = [`新增 ${result.created.length} 篇`];
      if (result.duplicated.length) parts.push(`重复跳过 ${result.duplicated.length} 篇`);
      if (result.rejected.length) parts.push(`拒绝 ${result.rejected.length} 篇`);
      toast.show(
        `上传完成：${parts.join("，")}`,
        result.rejected.length > 0 && result.created.length === 0 ? "error" : "success",
      );
      result.rejected.forEach((item) => toast.show(`${item.filename}：${item.reason}`, "error"));
      await loadDocs(selectedKbId);
      await loadKbs(selectedKbId);
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "上传失败", "error");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleCreateKb() {
    const name = kbName.trim();
    if (!name || savingKb) return;
    setSavingKb(true);
    try {
      const kb = await api.createKb(name, kbDesc.trim());
      toast.show(`知识库「${kb.name}」创建成功`, "success");
      setKbModalOpen(false);
      setKbName("");
      setKbDesc("");
      await loadKbs(kb.id);
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "创建知识库失败", "error");
    } finally {
      setSavingKb(false);
    }
  }

  async function handleDeleteKb(kb: KnowledgeBase) {
    if (!window.confirm(`确定删除知识库「${kb.name}」吗？其中的 ${kb.document_count} 篇文档与索引也会被删除。`)) return;
    try {
      await api.deleteKb(kb.id);
      toast.show("知识库已删除", "success");
      await loadKbs(selectedKbId === kb.id ? null : selectedKbId);
      if (selectedKbId === kb.id) setSelectedKbId(null);
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "删除知识库失败", "error");
    }
  }

  async function handleDeleteDoc(doc: DocumentItem) {
    if (!window.confirm(`确定删除文档「${doc.title}」吗？其切片与向量索引会一并清理。`)) return;
    try {
      await api.deleteDocument(doc.id);
      toast.show("文档已删除", "success");
      await loadDocs(selectedKbId);
      await loadKbs(selectedKbId);
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "删除文档失败", "error");
    }
  }

  async function handleReindex(doc: DocumentItem) {
    try {
      await api.reindexDocument(doc.id);
      toast.show(`已提交「${doc.title}」重建索引`, "info");
      await loadDocs(selectedKbId);
      await loadKbs(selectedKbId);
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "重建索引失败", "error");
    }
  }

  async function openDetail(docId: number) {
    setDetailLoading(true);
    setDetail({} as DocumentDetail);
    try {
      setDetail(await api.getDocument(docId));
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "加载文档片段失败", "error");
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  }

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1 className="page-title">知识库管理</h1>
          <p className="page-desc">上传内部文档，自动完成解析、切片与向量化，供问答检索引用</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-primary" onClick={() => setKbModalOpen(true)}>
            ＋ 新建知识库
          </button>
        </div>
      </div>

      {loading ? (
        <div className="card card-body">
          <div className="skeleton" style={{ width: 200, height: 20 }} />
          <div className="skeleton" style={{ width: "60%", marginTop: 12 }} />
        </div>
      ) : (
        <div className="kb-layout">
          <div className="card">
            <div className="card-head">
              <h2 className="card-title">知识库列表</h2>
              <span className="card-sub">{kbs.length} 个</span>
            </div>
            <div className="card-body">
              {kbs.length === 0 ? (
                <EmptyState icon="📚" title="还没有知识库" desc="先创建一个知识库，再上传 PDF / Word / Markdown 文档" />
              ) : (
                <div className="kb-list">
                  {kbs.map((kb) => (
                    <div
                      key={kb.id}
                      className={`kb-item ${kb.id === selectedKbId ? "active" : ""}`}
                      onClick={() => setSelectedKbId(kb.id)}
                    >
                      <div className="kb-name">
                        <span className="ellipsis">{kb.name}</span>
                        <button
                          type="button"
                          className="btn-icon"
                          title="删除知识库"
                          onClick={(event) => {
                            event.stopPropagation();
                            void handleDeleteKb(kb);
                          }}
                        >
                          🗑
                        </button>
                      </div>
                      {kb.description ? <div className="kb-desc">{kb.description}</div> : null}
                      <div className="kb-meta">
                        <span>📄 {kb.document_count} 篇</span>
                        <span>🧩 {kb.chunk_count} 片段</span>
                        {kb.failed_count > 0 ? <span style={{ color: "var(--danger)" }}>⚠ 失败 {kb.failed_count}</span> : null}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="page" style={{ gap: 16 }}>
            {selectedKb ? (
              <>
                <div className="card">
                  <div className="card-head">
                    <div>
                      <h2 className="card-title">{selectedKb.name}</h2>
                      <div className="card-sub">{selectedKb.description || "暂无描述"}</div>
                    </div>
                    <div className="row">
                      <Badge tone="violet">{selectedKb.document_count} 篇文档</Badge>
                      <Badge tone="info">{selectedKb.chunk_count} 个片段</Badge>
                    </div>
                  </div>
                  <div className="card-body">
                    <div
                      className={`dropzone ${dragActive ? "dragging" : ""}`}
                      onClick={() => fileInputRef.current?.click()}
                      onDragOver={(event) => {
                        event.preventDefault();
                        setDragActive(true);
                      }}
                      onDragLeave={() => setDragActive(false)}
                      onDrop={(event) => {
                        event.preventDefault();
                        setDragActive(false);
                        void handleFiles(Array.from(event.dataTransfer.files));
                      }}
                    >
                      {uploading ? <Spinner /> : <span style={{ fontSize: 22 }}>⬆️</span>}
                      <div className="dropzone-title">
                        {uploading ? "正在上传并处理…" : "点击选择，或将文件拖拽到此处上传"}
                      </div>
                      <div className="dropzone-hint">
                        支持 PDF、Word（.docx）、Markdown（.md）、TXT，单文件 ≤ 20MB；相同内容自动去重
                      </div>
                      <input
                        ref={fileInputRef}
                        type="file"
                        multiple
                        accept=".pdf,.docx,.md,.markdown,.txt"
                        style={{ display: "none" }}
                        onChange={(event) => {
                          const files = event.target.files ? Array.from(event.target.files) : [];
                          if (files.length) void handleFiles(files);
                        }}
                      />
                    </div>
                  </div>
                </div>

                <div className="card">
                  <div className="card-head">
                    <h2 className="card-title">文档列表</h2>
                    <span className="card-sub">
                      {docs.length} 篇{processing ? " · 正在解析 / 向量化中…" : ""}
                    </span>
                  </div>
                  <div className="table-wrap">
                    {loadingDocs && docs.length === 0 ? (
                      <div className="card-body">
                        <div className="skeleton" />
                        <div className="skeleton" style={{ marginTop: 10 }} />
                      </div>
                    ) : docs.length === 0 ? (
                      <EmptyState
                        icon="📄"
                        title="该知识库还没有文档"
                        desc="上传第一份文档后，系统会自动解析、切片并建立向量与关键词索引"
                      />
                    ) : (
                      <table className="table">
                        <thead>
                          <tr>
                            <th>文档</th>
                            <th>状态</th>
                            <th>切片数</th>
                            <th>大小</th>
                            <th>更新时间</th>
                            <th style={{ textAlign: "right" }}>操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {docs.map((doc) => (
                            <tr key={doc.id}>
                              <td>
                                <div className="cell-title">{doc.title}</div>
                                <div className="cell-sub">
                                  {doc.filename} · {doc.file_type.toUpperCase()}
                                </div>
                                {doc.error_message ? (
                                  <div className="cell-sub" style={{ color: "var(--danger)" }}>
                                    ⚠ {doc.error_message}
                                  </div>
                                ) : null}
                              </td>
                              <td>
                                <Badge tone={statusTone(doc.status)} dot>
                                  {DOCUMENT_STATUS_LABELS[doc.status] ?? doc.status}
                                </Badge>
                              </td>
                              <td>{doc.chunk_count}</td>
                              <td>{formatBytes(doc.size_bytes)}</td>
                              <td title={doc.updated_at}>{formatRelative(doc.updated_at)}</td>
                              <td>
                                <div className="table-actions">
                                  <button type="button" className="btn btn-sm btn-ghost" onClick={() => void openDetail(doc.id)}>
                                    查看片段
                                  </button>
                                  <button
                                    type="button"
                                    className="btn btn-sm btn-ghost"
                                    disabled={doc.status === "queued" || doc.status === "processing"}
                                    onClick={() => void handleReindex(doc)}
                                  >
                                    重建索引
                                  </button>
                                  <button type="button" className="btn btn-sm btn-danger" onClick={() => void handleDeleteDoc(doc)}>
                                    删除
                                  </button>
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                </div>
              </>
            ) : (
              <div className="card">
                <EmptyState
                  icon="👈"
                  title="请选择或新建一个知识库"
                  desc="每个知识库是一组独立的文档集合，问答时可按知识库范围进行检索"
                />
              </div>
            )}
          </div>
        </div>
      )}

      <Modal
        open={kbModalOpen}
        title="新建知识库"
        onClose={() => setKbModalOpen(false)}
        footer={
          <>
            <button type="button" className="btn btn-ghost" onClick={() => setKbModalOpen(false)}>
              取消
            </button>
            <button type="button" className="btn btn-primary" disabled={savingKb || !kbName.trim()} onClick={() => void handleCreateKb()}>
              {savingKb ? "创建中…" : "创建"}
            </button>
          </>
        }
      >
        <div className="field">
          <label className="field-label">知识库名称</label>
          <input
            className="input"
            value={kbName}
            onChange={(event) => setKbName(event.target.value)}
            placeholder="例如：客服工单知识库"
            autoFocus
          />
        </div>
        <div className="field">
          <label className="field-label">描述（可选）</label>
          <textarea
            className="textarea"
            value={kbDesc}
            onChange={(event) => setKbDesc(event.target.value)}
            placeholder="说明这个知识库的适用场景与维护负责人"
          />
        </div>
      </Modal>

      <Modal
        open={detail !== null}
        title={detail && detail.title ? `文档片段 · ${detail.title}` : "文档片段"}
        onClose={() => setDetail(null)}
        wide
      >
        {detailLoading ? (
          <div className="skeleton" style={{ height: 90 }} />
        ) : detail && detail.chunks ? (
          <>
            <div className="row wrap">
              <Badge tone={statusTone(detail.status)}>{DOCUMENT_STATUS_LABELS[detail.status] ?? detail.status}</Badge>
              <span className="muted">
                {detail.filename} · {formatBytes(detail.size_bytes)} · 共 {detail.chunks.length} 个片段
              </span>
            </div>
            <div className="chunk-list">
              {detail.chunks.map((chunk) => (
                <div className="chunk-item" key={chunk.id}>
                  <div className="chunk-head">
                    <span className="ellipsis">
                      #{chunk.chunk_index + 1} {chunk.section || "（无章节）"}
                      {chunk.page_no ? ` · 第 ${chunk.page_no} 页` : ""}
                    </span>
                    <span style={{ whiteSpace: "nowrap" }}>约 {chunk.token_count} tokens</span>
                  </div>
                  <div className="chunk-content">{chunk.content}</div>
                </div>
              ))}
            </div>
          </>
        ) : null}
      </Modal>
    </div>
  );
}
