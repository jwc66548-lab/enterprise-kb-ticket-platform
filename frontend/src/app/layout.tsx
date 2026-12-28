import type { Metadata } from "next";
import type { ReactNode } from "react";

import Sidebar from "@/components/Sidebar";
import { ToastProvider } from "@/components/Toast";
import "./globals.css";

export const metadata: Metadata = {
  title: "企业知识库智能问答与工单协同平台",
  description: "支持文档入库、RAG 流式问答、引用溯源与工单流转的一站式内部知识平台",
  icons: { icon: "/favicon.svg" },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <ToastProvider>
          <div className="app-shell">
            <Sidebar />
            <main className="app-main">{children}</main>
          </div>
        </ToastProvider>
      </body>
    </html>
  );
}
