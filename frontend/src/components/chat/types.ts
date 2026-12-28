import type { Citation } from "@/lib/types";

export interface ChatMessage {
  key: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  cached?: boolean;
  latencyMs?: number | null;
  firstTokenMs?: number | null;
  noContext?: boolean;
  streaming?: boolean;
  error?: string;
  messageId?: number;
  feedback?: "helpful" | "unhelpful" | null;
  createdAt?: string;
}
