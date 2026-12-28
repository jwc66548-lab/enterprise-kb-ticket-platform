# 架构设计说明

## 1. 总体分层

```
┌──────────────────────────────────────────────────────────────────────┐
│  前端（Next.js 15 App Router + TypeScript）                           │
│  /  概览   /knowledge 知识库   /chat 智能问答   /tickets 工单协同       │
│  lib/api.ts（REST 客户端）  lib/sse.ts（POST + SSE 流式解析）            │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ REST / SSE (JSON)
┌───────────────────────────────▼──────────────────────────────────────┐
│  后端（FastAPI）                                                      │
│  api/routes/  →  services/  →  db/models.py                          │
│  ├─ knowledge.py  DocumentService  解析 / 切片 / 向量化 / 去重 / 重建   │
│  ├─ chat.py       RAGService       缓存 → 检索 → 截断 → 生成 → 引用溯源  │
│  │                HybridRetriever  向量召回 + BM25 + RRF + Rerank      │
│  ├─ tickets.py    TicketService    状态机 / 自动分类 / 时间线 / 相似检测 │
│  └─ system.py     健康检查 / 概览指标                                   │
│  core/  config.py（pydantic-settings） logging.py（JSON + request_id）  │
│         exceptions.py（统一错误结构）                                   │
└───────┬──────────────────┬────────────────────┬──────────────────────┘
        │                  │                    │
   PostgreSQL/SQLite   Redis/内存缓存      LLM / Embedding
   （业务 + 向量索引）   （高频问答缓存）     （OpenAI 兼容 / 离线降级）
```

## 2. 数据模型

| 表 | 说明 | 关键字段 |
| --- | --- | --- |
| `knowledge_bases` | 知识库 | `name`（唯一）、`description` |
| `documents` | 文档 | `kb_id`、`title`、`filename`、`file_type`、`size_bytes`、`sha256`、`status`（queued/processing/ready/failed）、`error_message`、`chunk_count` |
| `document_chunks` | 切片 | `document_id`、`kb_id`、`chunk_index`、`section`（标题路径）、`page_no`、`content`、`char_start`、`char_end`、`token_count`；唯一约束 `(document_id, chunk_index)` |
| `vector_index_entries` | 向量索引元数据表 | `chunk_id`（唯一）、`document_id`、`kb_id`、`model`（provider:model:dim）、`dim`、`norm`、`vector`（float32 二进制）、索引 `(kb_id, model)` |
| `conversations` | 会话 | `title`、`kb_ids`（JSON）、`message_count` |
| `messages` | 消息 | `conversation_id`、`role`、`content`、`citations`（JSON，含分数与 `used` 标记）、`cached`、`latency_ms`、`first_token_ms`、`feedback` |
| `tickets` | 工单 | `code`（TK-YYYYMMDD-XXXX）、`title`、`description`、`category`、`priority`、`status`、`assignee`、`conversation_id`、`message_id`、`resolved_at` |
| `ticket_events` | 工单时间线 | `ticket_id`、`action`（created / updated / transition）、`actor`、`note` |

**设计要点**

- 时间统一存无时区 UTC（`utcnow()`），接口序列化为带 `Z` 的 ISO 字符串，避免 SQLite / PostgreSQL 行为差异。
- `vector_index_entries` 独立于 `document_chunks`，记录模型标识与维度：切换向量模型后旧向量不会被误用，可随时「重建索引」。
- 删除链路：知识库 → 文档 → 切片级联删除；向量表通过 `ON DELETE CASCADE` + 服务层显式清理，SQLite 连接开启 `PRAGMA foreign_keys=ON`。

## 3. 关键设计决策

### 3.1 向量检索：本地矩阵 vs 外部向量库

- 默认把向量以 `float32` 二进制存入 `vector_index_entries`，进程内缓存为 `numpy` 矩阵，查询用一次矩阵乘法完成余弦相似度；缓存戳为 `(count, max(id))`，任何写入/删除都会自动失效。
- 对 500+ 篇文档（数千到数万切片）规模，单次检索在毫秒级；后续可平滑迁移到 `pgvector`（Docker 编排已使用 `pgvector/pgvector:pg16` 镜像），业务接口无需变更。

### 3.2 关键词召回：BM25

- 中文按 bigram、英文数字按词切分，维护每知识库的内存倒排索引（tf、df、avgdl），随切片表变化自动重建。
- 与向量召回结果用 RRF（`k=60`）融合，天然规避两路分数量纲不一致的问题。

### 3.3 Rerank 精排

- 默认 `HeuristicReranker`：特征融合（融合分 / 向量分 / BM25 / query 覆盖率 / 标题章节命中 / 短语命中），无外部依赖、可解释、可单测。
- 需要更强效果时可替换为 Cross-Encoder 或 LLM 精排，`BaseReranker` 接口保持不变（`rerank(query, candidates, top_n)`）。

### 3.4 相关性门控（降幻觉）

- 问题与知识库完全无关时（例如“公司年会在哪个酒店举办？”），不能因为向量召回总有 TopK 就强行作答。
- 规则：`max(query_coverage) >= 0.25` 或 `max(vector_score) >= 0.15` 才进入生成环节，否则直接返回标准拒答话术并引导转工单。
- `min_query_coverage` / `min_vector_score` 可在 `.env` 中按语料与向量模型调整（不同 embedding 的余弦分布差异很大）。

### 3.5 离线降级（无 Key 可运行）

- `Settings.resolved_llm()` / `resolved_embedding()` 统一决策：没有 API Key 时分别降级为 `OfflineExtractiveLLM`（抽取式回答 + 引用标记）与 `LocalHashEmbedder`（blake2b 特征哈希 + sublinear TF，确定性、可持久化）。
- 意义：本地开发、CI、演示环境不依赖任何外部服务；评测结果可复现。

### 3.6 缓存

- 抽象 `BaseCache`：`RedisCache`（生产）与 `MemoryCache`（本地 / 测试 / Redis 故障降级，TTL + 容量上限 + 线程安全）。
- 缓存键 = `sha1(归一化问题 | 知识库范围 | TopK | LLM 模型 | 向量模型)`，避免不同范围/模型间串答案。
- 额外用 `stats:cache_hit` / `stats:cache_miss` 计数，概览页展示缓存命中率。
- 会话上下文目前从数据库读取最近 `history_turns * 2` 条消息，`session_cache_ttl` 预留给多轮上下文缓存。

### 3.7 文档处理流水线

- 上传接口只做同步校验与落盘（快速返回），解析 / 切片 / 向量化通过 `BackgroundTasks` 在后台执行；状态 `queued → processing → ready / failed`。
- 失败记录 `error_message`，前端展示原因并支持「重建索引」重试；解析失败会回滚切片与向量。
- 同知识库内按 `sha256` 去重：已成功文档跳过，失败文档复用记录重新处理。
- Markdown 按标题层级构建章节路径（如 `员工差旅报销管理制度 > 一、报销标准 > 2. 住宿费`），代码块内的 `#` 不会被误判为标题；PDF 按页分节、docx 按标题样式与表格解析。

### 3.8 工单状态机

```
open ──► in_progress ──► pending ──► in_progress
  │            │             │
  │            ▼             ▼
  └──────► resolved ──────► closed
             │  ▲              │
             └──┘(重开)         └──► open（重开）
```

- 合法流转见 `ALLOWED_TRANSITIONS`；非法流转返回 422 与可读的提示。
- `resolved` 写入 `resolved_at`，重新打开时清空。
- 自动分类（退款/账号/报销/人事/技术故障/产品使用）与优先级（紧急/高/中/低）基于关键词规则，可继续替换为模型判断。
- 分配策略：紧急工单优先给值班主客服，其余按现有工单数轮询。

### 3.9 可观测性与错误处理

- 每个请求生成或透传 `X-Request-ID`，写入 `ContextVar`，JSON 日志每条都带 `request_id`，响应头也会回传。
- 所有业务异常继承 `AppError`，统一返回 `{"error": {"code", "message"}}`；请求校验失败返回 `validation_error`。
- 访问日志记录 `method / path / status / duration_ms`。

## 4. 演进方向

| 现状 | 后续可演进 |
| --- | --- |
| 向量存表 + numpy 矩阵 | 切换 pgvector / Milvus，支持百万级切片与过滤检索 |
| 后台任务（BackgroundTasks） | 引入 Celery / Arq + Redis 队列，支持大文件并发解析与进度推送 |
| 启发式 Rerank | Cross-Encoder（bge-reranker）或 LLM Listwise Rerank |
| 单租户 | 增加用户体系与知识库权限（RBAC） |
| 静态分配规则 | 工单 SLA、自动升级、企业微信 / 飞书通知 |
