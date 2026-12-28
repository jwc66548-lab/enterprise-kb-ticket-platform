export const TICKET_STATUS_LABELS: Record<string, string> = {
  open: "待处理",
  in_progress: "处理中",
  pending: "待客户回复",
  resolved: "已解决",
  closed: "已关闭",
};

export const TICKET_PRIORITY_LABELS: Record<string, string> = {
  low: "低",
  medium: "中",
  high: "高",
  urgent: "紧急",
};

export const TICKET_CATEGORIES = ["账号与权限", "费用报销", "人事考勤", "产品使用", "退款售后", "技术故障", "其他"];

export const DOCUMENT_STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  processing: "处理中",
  ready: "已就绪",
  failed: "处理失败",
};

export function formatBytes(bytes: number): string {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function formatRelative(iso: string | null | undefined): string {
  if (!iso) return "-";
  const date = new Date(iso);
  const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
  if (Number.isNaN(diffSec)) return iso;
  if (diffSec < 60) return "刚刚";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
  if (diffSec < 86400 * 7) return `${Math.floor(diffSec / 86400)} 天前`;
  return formatDateTime(iso);
}

export type Tone = "success" | "info" | "warn" | "danger" | "neutral" | "violet";

export function statusTone(status: string): Tone {
  switch (status) {
    case "ready":
    case "resolved":
      return "success";
    case "queued":
    case "processing":
    case "in_progress":
      return "info";
    case "pending":
    case "high":
      return "warn";
    case "failed":
    case "urgent":
      return "danger";
    case "closed":
      return "neutral";
    default:
      return "neutral";
  }
}

export function priorityTone(priority: string): Tone {
  switch (priority) {
    case "urgent":
      return "danger";
    case "high":
      return "warn";
    case "medium":
      return "info";
    default:
      return "neutral";
  }
}
