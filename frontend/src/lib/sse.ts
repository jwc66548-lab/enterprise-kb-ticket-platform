import { API_BASE, ApiError } from "./api";
import type { ChatMeta, ChatRequestPayload, ChatResponse, SourcesPayload } from "./types";

export interface StreamHandlers {
  onMeta?: (meta: ChatMeta) => void;
  onSources?: (payload: SourcesPayload) => void;
  onDelta?: (content: string) => void;
  onDone?: (done: ChatResponse) => void;
  onError?: (message: string, code: string) => void;
}

function dispatchBlock(raw: string, handlers: StreamHandlers): void {
  let event = "message";
  const dataLines: string[] = [];
  for (const line of raw.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
  }
  if (!dataLines.length) return;

  let data: unknown;
  try {
    data = JSON.parse(dataLines.join("\n"));
  } catch {
    return;
  }

  switch (event) {
    case "meta":
      handlers.onMeta?.(data as ChatMeta);
      break;
    case "sources":
      handlers.onSources?.(data as SourcesPayload);
      break;
    case "delta":
      handlers.onDelta?.((data as { content?: string }).content ?? "");
      break;
    case "done":
      handlers.onDone?.(data as ChatResponse);
      break;
    case "error": {
      const payload = data as { message?: string; code?: string };
      handlers.onError?.(payload.message ?? "服务异常，请稍后重试", payload.code ?? "error");
      break;
    }
    default:
      break;
  }
}

/**
 * 以 POST + SSE 方式调用后端流式问答接口。
 * 事件顺序：meta → sources → delta* → done；异常时触发 error 事件或抛出 ApiError。
 */
export async function streamChat(
  payload: ChatRequestPayload,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(payload),
      signal,
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new ApiError("无法连接后端服务，请确认后端已启动", 0, "network_error");
  }

  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`;
    let code = "http_error";
    try {
      const data = await response.json();
      if (data?.error?.message) {
        message = data.error.message;
        code = data.error.code ?? code;
      }
    } catch {
      // ignore
    }
    throw new ApiError(message, response.status, code);
  }

  if (!response.body) {
    throw new ApiError("当前浏览器不支持流式响应", 0, "stream_unsupported");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      if (block.trim()) dispatchBlock(block, handlers);
      boundary = buffer.indexOf("\n\n");
    }
  }
  if (buffer.trim()) dispatchBlock(buffer, handlers);
}
