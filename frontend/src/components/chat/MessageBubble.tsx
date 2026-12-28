"use client";

import type { ReactNode } from "react";

import { Badge } from "@/components/ui";
import type { Citation } from "@/lib/types";

import type { ChatMessage } from "./types";

interface MessageBubbleProps {
  message: ChatMessage;
  activeCitationIndex: number | null;
  onCitationClick: (index: number) => void;
  onCopy: () => void;
  onTicket: () => void;
  ticketBusy: boolean;
  onFeedback: (value: "helpful" | "unhelpful") => void;
  feedbackBusy: boolean;
}

function renderWithCitations(
  content: string,
  citations: Citation[],
  activeIndex: number | null,
  onCiteClick: (index: number) => void,
): ReactNode[] {
  const parts = content.split(/(\[\d{1,2}\])/g);
  return parts.map((part, i) => {
    const match = /^\[(\d{1,2})\]$/.exec(part);
    if (match) {
      const index = Number(match[1]);
      if (citations.some((citation) => citation.index === index)) {
        return (
          <button
            key={i}
            type="button"
            className={`cite-chip ${activeIndex === index ? "active" : ""}`}
            onClick={() => onCiteClick(index)}
            title={`查看引用来源 [${index}]`}
          >
            [{index}]
          </button>
        );
      }
    }
    return <span key={i}>{part}</span>;
  });
}

export default function MessageBubble({
  message,
  activeCitationIndex,
  onCitationClick,
  onCopy,
  onTicket,
  ticketBusy,
  onFeedback,
  feedbackBusy,
}: MessageBubbleProps) {
  const isUser = message.role === "user";
  const showMeta = !isUser && !message.streaming && !message.error && Boolean(message.content);

  return (
    <div className={`msg ${isUser ? "msg-user" : "msg-assistant"}`}>
      <div className="msg-avatar">{isUser ? "我" : "AI"}</div>
      <div className="msg-col">
        <div className={`msg-bubble ${message.error ? "msg-error" : ""} ${isUser ? "" : "plain"}`}>
          {isUser ? (
            message.content
          ) : message.streaming && !message.content ? (
            <span className="typing-dots" aria-label="正在生成">
              <span />
              <span />
              <span />
            </span>
          ) : message.error ? (
            `⚠ ${message.error}`
          ) : (
            renderWithCitations(message.content, message.citations, activeCitationIndex, onCitationClick)
          )}
        </div>

        {showMeta ? (
          <>
            <div className="msg-meta">
              {message.cached ? <Badge tone="info">缓存命中</Badge> : null}
              {message.noContext ? <Badge tone="warn">未命中知识库</Badge> : null}
              {typeof message.latencyMs === "number" ? <span>耗时 {(message.latencyMs / 1000).toFixed(2)}s</span> : null}
              {typeof message.firstTokenMs === "number" && message.firstTokenMs > 0 ? (
                <span>首字 {message.firstTokenMs}ms</span>
              ) : null}
            </div>
            <div className="msg-actions">
              <button type="button" className="msg-action-btn" onClick={onCopy}>
                📋 复制
              </button>
              {message.messageId ? (
                <button type="button" className="msg-action-btn" onClick={onTicket} disabled={ticketBusy}>
                  {ticketBusy ? "创建中…" : "🎫 转工单"}
                </button>
              ) : null}
              {message.messageId ? (
                <>
                  <button
                    type="button"
                    className={`msg-action-btn ${message.feedback === "helpful" ? "active" : ""}`}
                    onClick={() => onFeedback("helpful")}
                    disabled={feedbackBusy}
                  >
                    👍 有帮助
                  </button>
                  <button
                    type="button"
                    className={`msg-action-btn ${message.feedback === "unhelpful" ? "active" : ""}`}
                    onClick={() => onFeedback("unhelpful")}
                    disabled={feedbackBusy}
                  >
                    👎 需改进
                  </button>
                </>
              ) : null}
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
}
