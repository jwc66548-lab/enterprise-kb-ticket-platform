export interface LLMInfo {
  provider: string;
  model: string;
  mode: string;
}

export interface EmbeddingInfo {
  provider: string;
  model: string;
  dim: number;
}

export interface HealthResponse {
  status: string;
  app: string;
  version: string;
  env: string;
  database: string;
  cache_backend: string;
  llm: LLMInfo;
  embedding: EmbeddingInfo;
  chunks: number;
  vectors: number;
}

export interface MetricsOverview {
  knowledge_bases: number;
  documents_total: number;
  documents_ready: number;
  documents_failed: number;
  chunks_total: number;
  vectors_total: number;
  conversations_total: number;
  messages_total: number;
  tickets_total: number;
  tickets_by_status: Record<string, number>;
  tickets_by_priority: Record<string, number>;
  avg_latency_ms: number;
  p95_latency_ms: number;
  cache_hit_rate: number;
  citation_rate: number;
  cache_backend: string;
  llm: LLMInfo;
  embedding: EmbeddingInfo;
}

export interface KnowledgeBase {
  id: number;
  name: string;
  description: string;
  document_count: number;
  chunk_count: number;
  failed_count: number;
  created_at: string;
  updated_at: string;
}

export type DocumentStatus = "queued" | "processing" | "ready" | "failed";

export interface DocumentItem {
  id: number;
  kb_id: number;
  title: string;
  filename: string;
  file_type: string;
  size_bytes: number;
  status: DocumentStatus | string;
  error_message: string | null;
  chunk_count: number;
  created_at: string;
  updated_at: string;
}

export interface Chunk {
  id: number;
  chunk_index: number;
  section: string;
  page_no: number | null;
  content: string;
  char_start: number;
  char_end: number;
  token_count: number;
}

export interface DocumentDetail extends DocumentItem {
  chunks: Chunk[];
}

export interface DocumentListResponse {
  total: number;
  items: DocumentItem[];
}

export interface UploadResult {
  kb_id: number;
  created: DocumentItem[];
  duplicated: DocumentItem[];
  rejected: { filename: string; reason: string }[];
}

export interface Citation {
  index: number;
  chunk_id: number;
  document_id: number;
  document_title: string;
  section: string;
  snippet: string;
  content: string;
  vector_score: number;
  keyword_score: number;
  fusion_score: number;
  rerank_score: number;
  used: boolean;
}

export interface ChatRequestPayload {
  question: string;
  kb_ids?: number[];
  conversation_id?: number;
  top_k?: number;
  use_cache?: boolean;
}

export interface ChatMeta {
  conversation_id: number;
  user_message_id: number;
}

export interface SourcesPayload {
  citations: Citation[];
  cached: boolean;
}

export interface ChatResponse {
  conversation_id: number;
  user_message_id: number;
  assistant_message_id: number;
  answer: string;
  citations: Citation[];
  latency_ms: number;
  first_token_ms: number | null;
  cached: boolean;
  llm_provider: string;
  llm_model: string;
  no_context: boolean;
}

export interface MessageOut {
  id: number;
  conversation_id: number;
  role: "user" | "assistant" | string;
  content: string;
  citations: Citation[];
  cached: boolean;
  latency_ms: number | null;
  first_token_ms: number | null;
  feedback: string | null;
  created_at: string;
}

export interface ConversationItem {
  id: number;
  title: string;
  kb_ids: number[];
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends ConversationItem {
  messages: MessageOut[];
}

export type TicketStatus = "open" | "in_progress" | "pending" | "resolved" | "closed";
export type TicketPriority = "low" | "medium" | "high" | "urgent";

export interface TicketItem {
  id: number;
  code: string;
  title: string;
  description: string;
  category: string;
  priority: TicketPriority | string;
  status: TicketStatus | string;
  assignee: string | null;
  kb_id: number | null;
  conversation_id: number | null;
  message_id: number | null;
  created_by: string;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TicketEvent {
  id: number;
  ticket_id: number;
  action: string;
  actor: string;
  note: string;
  created_at: string;
}

export interface TicketDetail extends TicketItem {
  events: TicketEvent[];
}

export interface TicketListResponse {
  total: number;
  items: TicketItem[];
}

export interface TicketStats {
  total: number;
  by_status: Record<string, number>;
  by_priority: Record<string, number>;
}

export interface SimilarTicket {
  id: number;
  code: string;
  title: string;
  status: string;
  similarity: number;
}
