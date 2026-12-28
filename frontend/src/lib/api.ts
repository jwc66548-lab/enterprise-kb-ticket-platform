import type {
  ChatRequestPayload,
  ChatResponse,
  ConversationDetail,
  ConversationItem,
  DocumentDetail,
  DocumentItem,
  DocumentListResponse,
  HealthResponse,
  KnowledgeBase,
  MessageOut,
  MetricsOverview,
  SimilarTicket,
  TicketDetail,
  TicketItem,
  TicketListResponse,
  TicketStats,
  TicketStatus,
  UploadResult,
} from "./types";

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code = "error") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function parseError(response: Response): Promise<ApiError> {
  let message = `请求失败（HTTP ${response.status}）`;
  let code = "http_error";
  try {
    const data = await response.json();
    if (data?.error?.message) {
      message = data.error.message;
      code = data.error.code ?? code;
    } else if (typeof data?.detail === "string") {
      message = data.detail;
    } else if (Array.isArray(data?.detail)) {
      message = data.detail.map((item: { msg?: string }) => item.msg ?? JSON.stringify(item)).join("；");
    }
  } catch {
    // 响应不是 JSON，使用默认文案
  }
  return new ApiError(message, response.status, code);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init });
  } catch {
    throw new ApiError("无法连接后端服务，请确认后端已启动（默认 http://localhost:8000）", 0, "network_error");
  }
  if (!response.ok) {
    throw await parseError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

function jsonBody(method: string, body: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export interface TicketCreatePayload {
  title: string;
  description?: string;
  category?: string;
  priority?: string;
  kb_id?: number | null;
  conversation_id?: number | null;
  assignee?: string | null;
}

export interface TicketUpdatePayload {
  title?: string;
  description?: string;
  category?: string;
  priority?: string;
  assignee?: string | null;
}

export const api = {
  // ---------- 系统 ----------
  health: () => request<HealthResponse>("/api/health"),
  overview: () => request<MetricsOverview>("/api/metrics/overview"),

  // ---------- 知识库 ----------
  listKbs: () => request<KnowledgeBase[]>("/api/kbs"),
  createKb: (name: string, description = "") => request<KnowledgeBase>("/api/kbs", jsonBody("POST", { name, description })),
  deleteKb: (id: number) => request<void>(`/api/kbs/${id}`, { method: "DELETE" }),

  // ---------- 文档 ----------
  listDocuments: (kbId?: number, limit = 200) =>
    request<DocumentListResponse>(`/api/documents?limit=${limit}${kbId ? `&kb_id=${kbId}` : ""}`),
  getDocument: (id: number) => request<DocumentDetail>(`/api/documents/${id}`),
  deleteDocument: (id: number) => request<void>(`/api/documents/${id}`, { method: "DELETE" }),
  reindexDocument: (id: number) => request<DocumentItem>(`/api/documents/${id}/reindex`, { method: "POST" }),
  uploadDocuments: (kbId: number, files: File[]) => {
    const form = new FormData();
    form.append("kb_id", String(kbId));
    files.forEach((file) => form.append("files", file, file.name));
    return request<UploadResult>("/api/documents/upload", { method: "POST", body: form });
  },

  // ---------- 问答 ----------
  chatSuggestions: () => request<string[]>("/api/chat/suggestions"),
  ask: (payload: ChatRequestPayload) => request<ChatResponse>("/api/chat/ask", jsonBody("POST", payload)),
  sendFeedback: (messageId: number, feedback: "helpful" | "unhelpful" | null) =>
    request<MessageOut>(`/api/messages/${messageId}/feedback`, jsonBody("PATCH", { feedback })),

  // ---------- 会话 ----------
  listConversations: () => request<ConversationItem[]>("/api/conversations"),
  createConversation: (kbIds: number[] = []) => request<ConversationItem>("/api/conversations", jsonBody("POST", { kb_ids: kbIds })),
  getConversation: (id: number) => request<ConversationDetail>(`/api/conversations/${id}`),
  deleteConversation: (id: number) => request<void>(`/api/conversations/${id}`, { method: "DELETE" }),

  // ---------- 工单 ----------
  listTickets: (params: { status?: string; priority?: string; category?: string; q?: string; limit?: number } = {}) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== "") query.set(key, String(value));
    });
    const qs = query.toString();
    return request<TicketListResponse>(`/api/tickets${qs ? `?${qs}` : ""}`);
  },
  ticketStats: () => request<TicketStats>("/api/tickets/stats"),
  getTicket: (id: number) => request<TicketDetail>(`/api/tickets/${id}`),
  createTicket: (payload: TicketCreatePayload) => request<TicketItem>("/api/tickets", jsonBody("POST", payload)),
  createTicketFromMessage: (payload: { message_id: number; title?: string; category?: string; priority?: string }) =>
    request<TicketItem>("/api/tickets/from-message", jsonBody("POST", payload)),
  updateTicket: (id: number, payload: TicketUpdatePayload) =>
    request<TicketItem>(`/api/tickets/${id}`, jsonBody("PATCH", payload)),
  transitionTicket: (id: number, payload: { status: TicketStatus; actor?: string; note?: string }) =>
    request<TicketDetail>(`/api/tickets/${id}/transition`, jsonBody("POST", payload)),
  similarTickets: (text: string) => request<SimilarTicket[]>(`/api/tickets/similar?text=${encodeURIComponent(text)}`),
};
