"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { HealthResponse } from "@/lib/types";

const NAV_ITEMS = [
  { href: "/", label: "平台概览", icon: "📊" },
  { href: "/knowledge", label: "知识库", icon: "📚" },
  { href: "/chat", label: "智能问答", icon: "💬" },
  { href: "/tickets", label: "工单协同", icon: "🎫" },
];

export default function Sidebar() {
  const pathname = usePathname();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [online, setOnline] = useState<boolean | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .health()
      .then((data) => {
        if (!alive) return;
        setHealth(data);
        setOnline(true);
      })
      .catch(() => {
        if (alive) setOnline(false);
      });
    return () => {
      alive = false;
    };
  }, [pathname]);

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-logo">◆</div>
        <div>
          <div className="brand-name">知识库 · 工单协同</div>
          <div className="brand-sub">RAG Intelligent Workspace</div>
        </div>
      </div>

      <nav className="nav">
        {NAV_ITEMS.map((item) => {
          const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
          return (
            <Link key={item.href} href={item.href} className={`nav-item ${active ? "active" : ""}`}>
              <span className="nav-icon">{item.icon}</span>
              <span>{item.label}</span>
            </Link>
          );
        })}
      </nav>

      <div className="sidebar-footer">
        <div className="health-line">
          <span className={`health-dot ${online === null ? "" : online ? "online" : "offline"}`} />
          <span>{online === null ? "正在检查后端…" : online ? "后端服务正常" : "后端服务未连接"}</span>
        </div>
        {health ? (
          <>
            <div>
              模型：{health.llm.provider} · {health.llm.mode === "offline" ? "离线模式" : health.llm.model}
            </div>
            <div>
              向量：{health.embedding.provider} · {health.embedding.dim} 维
            </div>
            <div>缓存：{health.cache_backend}</div>
          </>
        ) : null}
      </div>
    </aside>
  );
}
