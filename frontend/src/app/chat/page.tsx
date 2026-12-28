"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import CitationsPanel from "@/components/chat/CitationsPanel";
import MessageBubble from "@/components/chat/MessageBubble";
import type { ChatMessage } from "@/components/chat/types";
import { useToast } from "@/components/Toast";
import { EmptyState, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { formatRelative } from "@/lib/format";
import { streamChat } from "@/lib/sse";
import type { ConversationItem, KnowledgeBase } from "@/lib/types";

export default function ChatPage() {
  const toast = useToast();
  const router = useRouter();

  const [kbs, setKbs] = useState<KnowledgeBase[]>([]);
  const [selectedKbIds, setSelectedKbIds] = useState<number[]>([]);
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [currentConvId, setCurrentConvId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [loadingConv, setLoadingConv] = useState(false);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [activeCitation, setActiveCitation] = useState<{ key: string; index: number } | null>(null);
  const [ticketBusyKey, setTicketBusyKey] = useState<string | null>(null);
  const [feedbackBusyKey, setFeedbackBusyKey] = useState<string | null>(null);

  const scrollRef = useRef<HTMLDivElement>(null);

  const patchMessage = useCallback(
    (key: string, patch: Partial<ChatMessage> | ((message: ChatMessage) => Partial<ChatMessage>)) => {
      setMessages((prev) =>
        prev.map((message) =>
          message.key === key ? { ...message, ...(typeof patch === "function" ? patch(message) : patch) } : message,
        ),
      );
    },
    [],
  );

  const loadConversations = useCallback(async () => {
    try {
      setConversations(await api.listConversations());
    } catch {
      // 会话列表加载失败不阻塞问答
    }
  }, []);

  useEffect(() => {
    void loadConversations();
    api
      .listKbs()
      .then(setKbs)
      .catch(() => undefined);
    api
      .chatSuggestions()
      .then(setSuggestions)
      .catch(() => undefined);
  }, [loadConversations]);

  useEffect(() => {
    const container = scrollRef.current;
    if (!container) return;
    container.scrollTop = container.scrollHeight;
  }, [messages]);

  const panelMessage = useMemo<ChatMessage | null>(() => {
    if (activeCitation) {
      const hit = messages.find((message) => message.key === activeCitation.key);
      if (hit) return hit;
    }
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === "assistant" && messages[i].citations.length > 0) return messages[i];
    }
    return null;
  }, [messages, activeCitation]);

  function toggleKb(kbId: number) {
    setSelectedKbIds((prev) => (prev.includes(kbId) ? prev.filter((id) => id !== kbId) : [...prev, kbId]));
  }

  function startNewConversation() {
    if (sending) {
      toast.show("当前回答生成中，请稍候", "info");
      return;
    }
    setCurrentConvId(null);
    setMessages([]);
    setActiveCitation(null);
  }

  async function send(text?: string) {
    const question = (text ?? input).trim();
    if (!question || sending) return;

    setInput("");
    setActiveCitation(null);
    const stamp = Date.now();
    const userKey = `u-${stamp}`;
    const assistantKey = `a-${stamp}`;

    setMessages((prev) => [
      ...prev,
      { key: userKey, role: "user", content: question, citations: [] },
      { key: assistantKey, role: "assistant", content: "", citations: [], streaming: true },
    ]);
    setSending(true);

    const conversationId = currentConvId;
    try {
      await streamChat(
        {
          question,
          kb_ids: selectedKbIds.length > 0 ? selectedKbIds : undefined,
          conversation_id: conversationId ?? undefined,
        },
        {
          onMeta: (meta) => {
            setCurrentConvId(meta.conversation_id);
          },
          onSources: (payload) => {
            patchMessage(assistantKey, { citations: payload.citations, cached: payload.cached });
          },
          onDelta: (delta) => {
            patchMessage(assistantKey, (message) => ({ content: message.content + delta }));
          },
          onDone: (done) => {
            patchMessage(assistantKey, {
              content: done.answer,
              citations: done.citations,
              cached: done.cached,
              latencyMs: done.latency_ms,
              firstTokenMs: done.first_token_ms,
              noContext: done.no_context,
              messageId: done.assistant_message_id,
              streaming: false,
            });
          },
          onError: (message) => {
            patchMessage(assistantKey, { streaming: false, error: message });
          },
        },
      );
    } catch (err) {
      patchMessage(assistantKey, {
        streaming: false,
        error: err instanceof Error ? err.message : "请求失败，请稍后重试",
      });
    } finally {
      setSending(false);
      void loadConversations();
    }
  }

  async function selectConversation(conversationId: number) {
    if (sending) {
      toast.show("当前回答生成中，请稍候", "info");
      return;
    }
    setLoadingConv(true);
    setActiveCitation(null);
    try {
      const detail = await api.getConversation(conversationId);
      setCurrentConvId(conversationId);
      setMessages(
        detail.messages.map((message) => ({
          key: `m-${message.id}`,
          role: message.role === "user" ? "user" : "assistant",
          content: message.content,
          citations: message.citations ?? [],
          cached: message.cached,
          latencyMs: message.latency_ms,
          firstTokenMs: message.first_token_ms,
          messageId: message.id,
          feedback: (message.feedback as "helpful" | "unhelpful" | null) ?? null,
          createdAt: message.created_at,
        })),
      );
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "加载会话失败", "error");
    } finally {
      setLoadingConv(false);
    }
  }

  async function handleDeleteConversation(conversationId: number, event: React.MouseEvent) {
    event.stopPropagation();
    if (!window.confirm("确定删除该会话及其消息记录吗？")) return;
    try {
      await api.deleteConversation(conversationId);
      toast.show("会话已删除", "success");
      if (conversationId === currentConvId) {
        setCurrentConvId(null);
        setMessages([]);
      }
      await loadConversations();
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "删除会话失败", "error");
    }
  }

  async function handleCopy(message: ChatMessage) {
    try {
      await navigator.clipboard.writeText(message.content);
      toast.show("已复制到剪贴板", "success");
    } catch {
      toast.show("复制失败，请手动选择文本复制", "error");
    }
  }

  async function handleCreateTicket(message: ChatMessage) {
    if (!message.messageId || ticketBusyKey) return;
    setTicketBusyKey(message.key);
    try {
      const ticket = await api.createTicketFromMessage({ message_id: message.messageId });
      toast.show(`已创建工单 ${ticket.code}，正在跳转工单列表…`, "success");
      router.push(`/tickets?highlight=${ticket.id}`);
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "创建工单失败", "error");
    } finally {
      setTicketBusyKey(null);
    }
  }

  async function handleFeedback(message: ChatMessage, value: "helpful" | "unhelpful") {
    if (!message.messageId || feedbackBusyKey) return;
    const next = message.feedback === value ? null : value;
    setFeedbackBusyKey(message.key);
    try {
      await api.sendFeedback(message.messageId, next);
      patchMessage(message.key, { feedback: next });
      if (next) {
        toast.show(next === "helpful" ? "感谢反馈，已记录为有帮助" : "已记录，知识库管理员会复核该问题", "success");
      }
    } catch (err) {
      toast.show(err instanceof Error ? err.message : "提交反馈失败", "error");
    } finally {
      setFeedbackBusyKey(null);
    }
  }

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1 className="page-title">智能问答</h1>
          <p className="page-desc">混合检索 + 流式生成，每条结论都可点击 [编号] 溯源到原文片段</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-ghost" onClick={startNewConversation}>
            ＋ 新建会话
          </button>
        </div>
      </div>

      <div className="chat-layout">
        {/* 会话历史 */}
        <div className="card conv-panel">
          <div className="card-head">
            <h2 className="card-title">会话历史</h2>
            <span className="card-sub">{conversations.length} 个</span>
          </div>
          <div className="card-body">
            {loadingConv ? (
              <div className="skeleton" />
            ) : conversations.length === 0 ? (
              <div className="muted" style={{ fontSize: 12.5 }}>
                暂无会话，发送第一条问题后会自动创建
              </div>
            ) : (
              <div className="conv-list">
                {conversations.map((conversation) => (
                  <div
                    key={conversation.id}
                    className={`conv-item ${conversation.id === currentConvId ? "active" : ""}`}
                    onClick={() => void selectConversation(conversation.id)}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div className="conv-title">{conversation.title}</div>
                      <div className="conv-meta">
                        {conversation.message_count} 条消息 · {formatRelative(conversation.updated_at)}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn-icon"
                      title="删除会话"
                      onClick={(event) => void handleDeleteConversation(conversation.id, event)}
                    >
                      ✕
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* 对话主区域 */}
        <div className="card chat-main">
          <div className="chat-topbar">
            <div className="kb-filter">
              <span className="card-sub">检索范围：</span>
              <button
                type="button"
                className={`kb-chip ${selectedKbIds.length === 0 ? "active" : ""}`}
                onClick={() => setSelectedKbIds([])}
              >
                全部知识库
              </button>
              {kbs.map((kb) => (
                <button
                  key={kb.id}
                  type="button"
                  className={`kb-chip ${selectedKbIds.includes(kb.id) ? "active" : ""}`}
                  onClick={() => toggleKb(kb.id)}
                >
                  {kb.name}
                </button>
              ))}
            </div>
            {sending ? (
              <span className="row muted" style={{ fontSize: 12.5 }}>
                <Spinner /> 正在检索并生成…
              </span>
            ) : null}
          </div>

          <div className="chat-scroll" ref={scrollRef}>
            {messages.length === 0 ? (
              <div style={{ margin: "auto 0", width: "100%" }}>
                <EmptyState
                  icon="💬"
                  title="向企业知识库提问"
                  desc="基于向量召回 + 关键词召回 + Rerank 的混合检索生成回答，回答中的 [编号] 可直接溯源到原文"
                />
                {suggestions.length > 0 ? (
                  <div className="suggestions">
                    {suggestions.map((question) => (
                      <button key={question} type="button" className="suggestion-chip" onClick={() => void send(question)}>
                        {question}
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : (
              messages.map((message) => (
                <MessageBubble
                  key={message.key}
                  message={message}
                  activeCitationIndex={activeCitation?.key === message.key ? activeCitation.index : null}
                  onCitationClick={(index) => setActiveCitation({ key: message.key, index })}
                  onCopy={() => void handleCopy(message)}
                  onTicket={() => void handleCreateTicket(message)}
                  ticketBusy={ticketBusyKey === message.key}
                  onFeedback={(value) => void handleFeedback(message, value)}
                  feedbackBusy={feedbackBusyKey === message.key}
                />
              ))
            )}
          </div>

          <div className="chat-input-bar">
            <div className="chat-input-row">
              <textarea
                className="chat-input"
                rows={1}
                value={input}
                onChange={(event) => setInput(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    void send();
                  }
                }}
                placeholder="输入你的问题，Enter 发送，Shift + Enter 换行"
                disabled={sending}
              />
              <button type="button" className="btn btn-primary chat-send" onClick={() => void send()} disabled={sending || !input.trim()}>
                {sending ? <Spinner dark /> : "发送"}
              </button>
            </div>
            <div className="field-hint">
              回答仅依据所选知识库内容生成；若知识库未命中或回答无法解决问题，可点击回答下方「转工单」交由人工跟进。
            </div>
          </div>
        </div>

        {/* 引用面板 */}
        <CitationsPanel
          message={panelMessage}
          activeIndex={activeCitation?.index ?? null}
          onSelect={(index) => {
            if (panelMessage) setActiveCitation({ key: panelMessage.key, index });
          }}
        />
      </div>
    </div>
  );
}
