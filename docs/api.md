# API 文档

- 基础路径：`/api`
- 交互式文档：<http://localhost:8000/docs>
- 统一错误结构：

```json
{ "error": { "code": "not_found", "message": "知识库不存在" } }
```

| HTTP | code | 场景 |
| --- | --- | --- |
| 400 | `bad_request` | 通用业务错误 |
| 404 | `not_found` | 资源不存在（知识库 / 文档 / 会话 / 工单 / 消息） |
| 409 | `conflict` | 唯一约束冲突（知识库重名） |
| 422 | `validation_error` | 参数校验失败 / 非法状态流转 |
| 502 | `upstream_error` | 大模型或向量服务异常 |

---

## 1. 系统

### GET `/api/health`

```json
{
  "status": "ok",
  "app": "企业知识库智能问答与工单协同平台",
  "version": "1.0.0",
  "env": "dev",
  "database": "ok",
  "cache_backend": "memory",
  "llm": { "provider": "offline", "model": "extractive-demo", "mode": "offline" },
  "embedding": { "provider": "local", "model": "local-hash-v1", "dim": 512 },
  "chunks": 35,
  "vectors": 35
}
```

### GET `/api/metrics/overview`

返回平台概览：知识库数、文档总数 / 就绪 / 失败、切片数、向量数、会话数、消息数、工单总数与状态 / 优先级分布、平均响应时间、P95、缓存命中率、引用覆盖率、当前模型与缓存后端。

---

## 2. 知识库

### GET `/api/kbs`

```json
[
  {
    "id": 1,
    "name": "企业内部制度与客服知识库",
    "description": "差旅报销、考勤请假、VPN 账号、退款售后、部署运维等",
    "document_count": 6,
    "chunk_count": 35,
    "failed_count": 0,
    "created_at": "2026-12-28T13:10:00Z",
    "updated_at": "2026-12-28T13:10:00Z"
  }
]
```

### POST `/api/kbs`

请求：`{ "name": "客服工单知识库", "description": "可选" }`（名称重复返回 409）。

### PATCH `/api/kbs/{kb_id}`

请求：`{ "name": "可选", "description": "可选" }`。

### DELETE `/api/kbs/{kb_id}`

级联删除文档、切片、向量与原始文件，返回 `204`。

### GET `/api/kbs/{kb_id}/stats`

```json
{ "kb_id": 1, "by_status": { "ready": 6 }, "document_count": 6, "chunk_count": 35, "vector_count": 35 }
```

---

## 3. 文档

### POST `/api/documents/upload`

`multipart/form-data`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `kb_id` | int | 目标知识库 |
| `files` | file[] | 支持 `.pdf` `.docx` `.md` `.markdown` `.txt`，单文件 ≤ 20MB |

响应（201）：

```json
{
  "kb_id": 1,
  "created": [{ "id": 7, "title": "报销制度", "status": "queued", "chunk_count": 0, "...": "..." }],
  "duplicated": [{ "id": 3, "title": "员工差旅报销管理制度", "status": "ready", "chunk_count": 7 }],
  "rejected": [{ "filename": "script.exe", "reason": "不支持的文件类型 .exe，仅支持 ..." }]
}
```

> 上传接口立即返回，后台任务完成解析 / 切片 / 向量化。前端在有文档处于 `queued` / `processing` 时每 1.5s 轮询一次列表。

### GET `/api/documents?kb_id=&status=&q=&limit=100&offset=0`

```json
{ "total": 6, "items": [ { "id": 7, "title": "...", "filename": "...", "file_type": "md", "size_bytes": 1800, "status": "ready", "chunk_count": 6, "error_message": null } ] }
```

### GET `/api/documents/{document_id}`

文档详情 + 切片数组（`chunk_index`、`section`、`page_no`、`content`、`char_start`、`char_end`、`token_count`）。

### DELETE `/api/documents/{document_id}`

删除文档、切片、向量与原始文件，返回 `204`。

### POST `/api/documents/{document_id}/reindex`

重新解析并向量化，返回 `202` + 文档（状态 `queued`）。

### POST `/api/search`

仅检索、不调用大模型，用于调试召回质量：

```json
{ "query": "住宿费报销上限是多少？", "kb_ids": [1], "top_k": 5 }
```

```json
{
  "query": "住宿费报销上限是多少？",
  "latency_ms": 3.2,
  "hits": [
    {
      "chunk_id": 14,
      "document_id": 3,
      "document_title": "员工差旅报销管理制度",
      "section": "员工差旅报销管理制度 > 一、报销标准 > 2. 住宿费",
      "content": "- 一线城市（北京、上海、广州、深圳）：每人每晚上限 500 元。...",
      "vector_score": 0.3051,
      "keyword_score": 13.3662,
      "fusion_score": 0.032786,
      "rerank_score": 0.8319
    }
  ]
}
```

---

## 4. 问答

### POST `/api/chat/stream`（SSE）

请求：

```json
{ "question": "出差住宿费的报销标准是多少？", "kb_ids": [1], "conversation_id": null, "top_k": 5, "use_cache": true }
```

响应 `Content-Type: text/event-stream`，事件顺序：

| 事件 | data 示例 | 说明 |
| --- | --- | --- |
| `meta` | `{"conversation_id": 1, "user_message_id": 1}` | 会话与用户消息已落库 |
| `sources` | `{"citations": [...], "cached": false}` | 检索到的引用候选（含原文、分数、`used`） |
| `delta` | `{"content": "根据"}` | 回答增量，可多次 |
| `done` | `ChatResponse`（完整响应，含 `answer`、`assistant_message_id`、`latency_ms`、`first_token_ms`、`cached`、`no_context`） | 生成完成 |
| `error` | `{"code": "not_found", "message": "会话不存在或已被删除"}` | 发生错误时终止 |

SSE 原始格式：

```
event: meta
data: {"conversation_id": 1, "user_message_id": 1}

event: delta
data: {"content": "- 一线城市"}

event: done
data: {"conversation_id": 1, "...": "..."}
```

`Citation` 字段：`index`、`chunk_id`、`document_id`、`document_title`、`section`、`snippet`、`content`、`vector_score`、`keyword_score`、`fusion_score`、`rerank_score`、`used`。

### POST `/api/chat/ask`

与流式接口相同的请求体，返回完整 `ChatResponse`（内部消费同一事件流），用于评测脚本与第三方集成。

### GET `/api/chat/suggestions`

返回 5 条推荐问题（演示文档相关）。

---

## 5. 会话与反馈

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/conversations?limit=50` | 会话列表（按更新时间倒序） |
| POST | `/api/conversations` | `{ "title": "可选", "kb_ids": [] }` |
| GET | `/api/conversations/{id}` | 会话详情 + 全部消息（含引用） |
| DELETE | `/api/conversations/{id}` | 删除会话及消息 |
| PATCH | `/api/messages/{message_id}/feedback` | `{ "feedback": "helpful" | "unhelpful" | null }` |

---

## 6. 工单

### GET `/api/tickets`

查询参数：`status`、`priority`、`category`、`q`（匹配标题 / 描述 / 编号）、`limit`、`offset`。

```json
{
  "total": 3,
  "items": [
    {
      "id": 3,
      "code": "TK-20261228-0003",
      "title": "出差住宿费的报销标准是多少？",
      "description": "【用户问题】...\n\n【AI 回答】...\n\n【已参考的知识库来源】...",
      "category": "费用报销",
      "priority": "high",
      "status": "open",
      "assignee": "值班客服-3",
      "kb_id": null,
      "conversation_id": 1,
      "message_id": 2,
      "created_by": "ai-assistant",
      "resolved_at": null,
      "created_at": "2026-12-28T13:23:00Z",
      "updated_at": "2026-12-28T13:23:00Z"
    }
  ]
}
```

### GET `/api/tickets/stats`

```json
{ "total": 3, "by_status": { "open": 2, "in_progress": 1, "pending": 0, "resolved": 0, "closed": 0 }, "by_priority": { "low": 0, "medium": 1, "high": 2, "urgent": 0 } }
```

### GET `/api/tickets/similar?text=...`

返回相似度 ≥ 0.3 的进行中工单（Jaccard 词元相似度），用于新建工单时避免重复处理。

### POST `/api/tickets`

```json
{ "title": "新同事 VPN 无法登录", "description": "连接成功但访问 OA 超时", "category": "账号与权限", "priority": "high" }
```

### POST `/api/tickets/from-message`

```json
{ "message_id": 2, "title": "可选", "category": "可选", "priority": "可选" }
```

自动带出上一轮用户问题、AI 回答与已引用来源；未传分类 / 优先级时依据关键词自动判断。

### GET `/api/tickets/{ticket_id}`

工单详情 + `events` 时间线（`action`：`created` / `updated` / `transition`）。

### PATCH `/api/tickets/{ticket_id}`

可更新：`title`、`description`、`category`、`priority`、`assignee`；有变化时写入 `updated` 事件。

### POST `/api/tickets/{ticket_id}/transition`

```json
{ "status": "resolved", "actor": "客服工作台", "note": "已电话联系客户并确认方案" }
```

| 当前状态 | 允许流转到 |
| --- | --- |
| `open` | `in_progress`、`resolved`、`closed` |
| `in_progress` | `pending`、`resolved`、`closed` |
| `pending` | `in_progress`、`resolved`、`closed` |
| `resolved` | `closed`、`open` |
| `closed` | `open` |

非法流转返回 422，例如：`不允许从「已解决」流转到「处理中」`。
