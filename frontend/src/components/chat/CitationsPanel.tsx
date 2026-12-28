"use client";

import { useEffect, useState } from "react";

import { Badge, EmptyState } from "@/components/ui";

import type { ChatMessage } from "./types";

interface CitationsPanelProps {
  message: ChatMessage | null;
  activeIndex: number | null;
  onSelect: (index: number) => void;
}

export default function CitationsPanel({ message, activeIndex, onSelect }: CitationsPanelProps) {
  const [expanded, setExpanded] = useState<number | null>(null);

  useEffect(() => {
    setExpanded(null);
  }, [message?.key]);

  const citations = message?.citations ?? [];
  const usedCount = citations.filter((citation) => citation.used).length;

  return (
    <div className="card citations-panel">
      <div className="card-head">
        <div>
          <h2 className="card-title">引用来源</h2>
          <div className="card-sub">
            {citations.length > 0
              ? `${citations.length} 条检索结果 · ${usedCount} 条被引用`
              : "提问后在此查看命中的知识片段"}
          </div>
        </div>
      </div>
      <div className="card-body">
        {citations.length === 0 ? (
          <EmptyState icon="🔗" title="暂无引用" desc="命中知识库后，这里会展示每个片段的来源、原文与打分明细" />
        ) : (
          citations.map((citation) => {
            const isExpanded = expanded === citation.index;
            return (
              <div
                key={citation.chunk_id}
                className={`citation-card ${citation.used ? "used" : ""} ${activeIndex === citation.index ? "active" : ""}`}
                onClick={() => onSelect(citation.index)}
              >
                <div className="citation-head">
                  <div style={{ minWidth: 0 }}>
                    <div className="citation-title">
                      [{citation.index}] {citation.document_title}
                    </div>
                    {citation.section ? <div className="citation-section">{citation.section}</div> : null}
                  </div>
                  {citation.used ? <Badge tone="violet">已引用</Badge> : <Badge tone="neutral">候选</Badge>}
                </div>
                {isExpanded ? (
                  <div className="citation-full">{citation.content}</div>
                ) : (
                  <div className="citation-snippet">{citation.snippet}</div>
                )}
                <div className="citation-scores">
                  <span>向量 {citation.vector_score.toFixed(2)}</span>
                  <span>关键词 {citation.keyword_score.toFixed(2)}</span>
                  <span>精排 {citation.rerank_score.toFixed(2)}</span>
                </div>
                <button
                  type="button"
                  className="citation-toggle"
                  onClick={(event) => {
                    event.stopPropagation();
                    setExpanded(isExpanded ? null : citation.index);
                  }}
                >
                  {isExpanded ? "收起原文" : "展开完整片段"}
                </button>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
