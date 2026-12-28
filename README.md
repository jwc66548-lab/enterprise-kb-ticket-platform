# 企业知识库智能问答与工单协同平台

面向企业内部文档检索与客服工单场景的全栈平台：支持多格式文档上传、知识库管理、**RAG 流式问答**、**引用溯源**与**工单流转闭环**，解决传统关键词检索准确率低、客服重复回答多的问题。

- **前端**：Next.js 15（App Router）+ TypeScript + 原生 CSS 设计系统
- **后端**：FastAPI + SQLAlchemy 2.0 + Pydantic v2
- **存储**：PostgreSQL（本地默认 SQLite）、Redis（本地默认进程内缓存）、向量索引表（可平滑迁移 pgvector）
- **检索**：向量召回 + BM25 关键词召回 + RRF 融合 + Rerank 精排 + 相关性门控
- **模型**：OpenAI 兼容协议（DeepSeek / OpenAI），**未配置 API Key 时自动降级为离线摘录模式**，保证全链路可演示、可测试
- **工程化**：Docker Compose、统一 JSON 日志 + request_id、异常处理、pytest（32 项）、RAG 评测集与评测脚本

---

## 目录

- [功能一览](#功能一览)
- [系统架构](#系统架构)
- [目录结构](#目录结构)
- [快速开始](#快速开始)
- [接入真实大模型与前端口配置](#接入真实大模型与向量模型)
- [RAG 问答链路](#rag-问答链路)
- [API 一览](#api-一览)
- [评测与测试](#评测与测试)
- [简历要点与代码对照](#简历要点与代码对照)
- [文档索引](#文档索引)

---

## 功能一览

| 模块 | 能力 |
| --- | --- |
| 知识库管理 | 知识库增删改查、文档上传（PDF / Word / Markdown / TXT）、服务器端解析、标题感知切片、向量化与索引；支持查看片段、重建索引、删除、同内容自动去重 |
| 智能问答 | SSE 流式回答、混合检索（向量 + BM25 + Rerank）、回答中的 `[编号]` 可点击溯源、引用面板展示原文与打分明细、会话历史管理、高频问题答案缓存、点赞/点踩反馈 |
| 工单协同 | 一键把 AI 回答「转工单」（自动带出问题、回答、引用来源）、手动建单、自动分类与优先级判断、按优先级轮询分配、状态机流转（5 个状态）、处理时间线、相似工单提醒 |
| 平台治理 | 平台概览指标（文档/片段/向量/会话/平均响应/P95/引用覆盖率/缓存命中率/工单分布）、`/api/health` 健康检查、统一 JSON 日志（含 request_id）、统一错误响应结构 |

---

## 系统架构

```mermaid
flowchart LR
    subgraph Client[浏览器]
        UI["Next.js 15 前端<br/>概览 / 知识库 / 智能问答 / 工单"]
    end

    subgraph API[FastAPI 后端]
        direction TB
        R1["知识库 & 文档 API"]
        R2["问答 API（SSE 流式）"]
        R3["工单 API"]
        R4["系统 / 指标 API"]
        DOC["DocumentService<br/>解析 → 切片 → 向量化"]
        RET["HybridRetriever<br/>向量召回 + BM25 + RRF + Rerank"]
        RAG["RAGService<br/>缓存 → 检索 → 上下文截断 → 生成 → 引用溯源"]
        TKT["TicketService<br/>状态机 / 自动分类 / 时间线"]
        CACHE["Cache<br/>Redis / 内存缓存"]
        LLM["LLM 客户端<br/>DeepSeek / OpenAI / 离线摘录"]
    end

    subgraph Data[存储]
        PG[("PostgreSQL / SQLite<br/>业务表 + 切片 + 向量索引表")]
        RD[("Redis")]
        FS[("本地存储 / 卷<br/>原始文档")]
    end

    UI -- "REST + SSE" --> API
    R1 --> DOC
    R2 --> RAG
    R3 --> TKT
    RAG --> RET --> PG
    RAG --> CACHE --> RD
    RAG --> LLM
    DOC --> PG
    DOC --> FS
    TKT --> PG
```

**问答时序**：

```mermaid
sequenceDiagram
    autonumber
    participant U as 前端
    participant A as FastAPI
    participant R as RAGService
    participant C as Cache
    participant H as HybridRetriever
    participant L as LLM

    U->>A: POST /api/chat/stream {question, kb_ids}
    A-->>U: event: meta（conversation_id / user_message_id）
    R->>C: 查询高频问答缓存
    alt 命中缓存
        C-->>R: 缓存答案 + 引用
        R-->>U: event: sources / delta* / done(cached=true)
    else 未命中
        R->>H: 混合检索
        H-->>R: TopN 片段（含向量/关键词/精排分数）
        R-->>U: event: sources（引用来源）
        R->>L: 上下文截断 + Prompt 模板 + 历史对话
        L-->>R: SSE 增量 token
        R-->>U: event: delta*（逐段推送）
        R->>R: 解析 [编号] 标记实际引用、落库、写缓存
        R-->>U: event: done（message_id / 延迟 / 引用）
    end
```

---

## 目录结构

```
企业知识库智能问答与工单协同平台/
├── README.md
├── docker-compose.yml            # PostgreSQL(pgvector) + Redis + 后端 + 前端
├── .env.example                  # 环境变量模板
├── docs/                         # 架构 / API / Prompt / 评测 / 故障排查
├── backend/
│   ├── requirements.txt
│   ├── pytest.ini
│   ├── Dockerfile
│   ├── app/
│   │   ├── main.py               # FastAPI 入口：中间件、异常处理、生命周期
│   │   ├── core/                 # 配置 / 日志 / 异常
│   │   ├── db/                   # 引擎、会话、ORM 模型
│   │   ├── schemas/              # Pydantic 请求 / 响应模型
│   │   ├── api/                  # 路由：知识库 / 问答 / 工单 / 系统
│   │   └── services/             # 解析、切片、向量化、检索、Rerank、RAG、缓存、工单、评测
│   ├── data/demo_docs/           # 6 篇演示文档（报销、考勤、VPN、退款、部署、维护规范）
│   ├── eval/                     # 评测集 + 评测脚本 + 报告
│   ├── scripts/seed_demo.py      # 一键导入演示数据
│   └── tests/                    # pytest（切片 / 检索 / API / 工单 / 评测）
└── frontend/
    ├── package.json
    ├── Dockerfile
    └── src/
        ├── app/                  # 页面：/、/knowledge、/chat、/tickets
        ├── components/           # Sidebar、Modal、Toast、UI、chat 组件
        └── lib/                  # API 客户端、SSE 解析、类型定义、格式化
```

---

## 快速开始

### 方式一：本地零依赖启动（推荐先体验）

> 默认使用 SQLite + 进程内缓存 + 本地哈希向量 + 离线摘录模式，**不需要 PostgreSQL / Redis / 任何 API Key**。

```powershell
# 1) 启动后端
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
python scripts/seed_demo.py           # 导入 6 篇演示文档 + 2 条示例工单（幂等）
uvicorn app.main:app --reload --port 8000

# 2) 启动前端（新开终端）
cd frontend
npm install
npm run dev                           # 打开 http://localhost:3000
```

- 前端：<http://localhost:3000>（概览 / 知识库 / 智能问答 / 工单协同）
- 后端接口文档：<http://localhost:8000/docs>
- 健康检查：<http://localhost:8000/api/health>

### 方式二：Docker Compose 一键部署

```powershell
# 可选：复制 .env.example 为 .env 并填写 LLM_API_KEY 等配置
docker compose up -d --build
```

启动后包含：`pgvector/pgvector:pg16` 数据库、`redis:7`、后端（自动导入演示文档）、前端（Next.js standalone 构建）。

| 服务 | 地址 |
| --- | --- |
| 前端 | <http://localhost:3000> |
| 后端 API / Swagger | <http://localhost:8000> / <http://localhost:8000/docs> |
| PostgreSQL | `localhost:5432`（kb / kb_password / kb） |
| Redis | `localhost:6379` |

### 方式三：仅运行测试

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest          # 32 passed
.\.venv\Scripts\python.exe eval\run_eval.py --seed --output eval\report.md
```

---

## 接入真实大模型与向量模型

在项目根目录创建 `.env`（参考 `.env.example`）：

```dotenv
# DeepSeek（OpenAI 兼容协议）
LLM_PROVIDER=deepseek
LLM_API_KEY=sk-xxxxxxxx
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat

# 向量模型：不配置 EMBEDDING_API_KEY 时继续使用本地哈希向量
EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=sk-xxxx
EMBEDDING_MODEL=text-embedding-3-small

# 生产 / Docker：PostgreSQL + Redis（不配置则使用 SQLite + 内存缓存）
# DATABASE_URL=postgresql+psycopg://kb:kb_password@localhost:5432/kb
# REDIS_URL=redis://localhost:6379/0
```

说明：

1. **未配置 `LLM_API_KEY`**：自动使用 `OfflineExtractiveLLM`（从命中的知识片段中抽取与问题最相关的句子并标注引用），流式输出、引用溯源、评测、工单转接全链路仍可用。
2. **切换向量模型后**，原有向量与新模型维度/空间不一致，系统只检索当前模型写入的向量；请在「知识库」页面点击「重建索引」（或重新上传文档）重建向量。
3. 若使用 OpenAI embedding，建议把 `MIN_VECTOR_SCORE` 调高（如 `0.35`），不同向量模型的余弦相似度分布差异较大。

---

## RAG 问答链路

1. **文档入库**：上传 → 校验（类型 / 大小 / SHA256 去重）→ 后台任务解析（Markdown 按标题层级、PDF 按页、docx 按标题样式与表格）→ 标题感知递归切片（默认 500 字 / 80 字重叠）→ 向量化（向量文本 = `标题 > 章节路径\n正文`）→ 写入 `document_chunks` 与 `vector_index_entries`。
2. **双路召回**：向量召回 Top12（numpy 矩阵余弦相似度，进程内缓存随数据变更自动失效） + 关键词召回 Top12（BM25，中文 bigram + 英文词，内存倒排索引自动失效）。
3. **RRF 融合**：`score = Σ 1/(rrf_k + rank)`，融合两路排名。
4. **Rerank 精排**：可解释的特征融合打分（融合分 0.30 + 向量分 0.15 + BM25 0.20 + query 词元覆盖率 0.20 + 标题/章节命中 0.10 + 短语命中 0.05），可替换为 Cross-Encoder / LLM 精排。
5. **相关性门控**：query 词元覆盖率 ≥ 0.25 或向量相似度 ≥ 0.15 才进入生成环节，否则直接返回「知识库中暂未找到相关内容」并引导转工单。
6. **上下文截断**：按字符预算（默认 3600 字）截断，保持 `[编号]` 与引用卡片一致。
7. **生成与引用溯源**：Prompt 要求仅依据参考资料作答并标注 `[n]`；回答完成后解析 `[n]` 标记，只有被真正引用的片段才标记 `used=true`，前端点击 `[n]` 定位到右侧引用卡片。
8. **缓存与落库**：高频问题答案按 `归一化问题 + 知识库范围 + TopK + 模型` 哈希缓存（Redis / 内存，默认 1 小时）；会话消息、延迟、引用与用户反馈全部落库，用于概览指标与后续评测。

---

## API 一览

基础路径：`/api`，完整文档见 <http://localhost:8000/docs> 或 [docs/api.md](docs/api.md)。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 健康检查（数据库 / 缓存 / 模型 / 向量） |
| GET | `/metrics/overview` | 平台概览指标 |
| GET / POST | `/kbs` | 知识库列表 / 新建 |
| PATCH / DELETE | `/kbs/{kb_id}` | 更新 / 删除知识库 |
| GET | `/kbs/{kb_id}/stats` | 知识库统计 |
| POST | `/documents/upload` | 批量上传文档（multipart，后台解析向量化） |
| GET | `/documents` | 文档列表（kb_id / status / q 过滤） |
| GET / DELETE | `/documents/{id}` | 文档详情（含切片）/ 删除 |
| POST | `/documents/{id}/reindex` | 重建索引 |
| POST | `/search` | 仅检索调试（返回两路分数与精排分数） |
| POST | `/chat/stream` | SSE 流式问答（meta → sources → delta* → done / error） |
| POST | `/chat/ask` | 同步问答（评测 / 集成） |
| GET | `/chat/suggestions` | 推荐问题 |
| GET / POST | `/conversations` | 会话列表 / 新建 |
| GET / DELETE | `/conversations/{id}` | 会话详情（含消息与引用）/ 删除 |
| PATCH | `/messages/{id}/feedback` | 回答反馈（helpful / unhelpful） |
| GET / POST | `/tickets` | 工单列表（状态 / 优先级 / 分类 / 关键词）/ 新建 |
| GET | `/tickets/stats` | 工单状态分布 |
| GET | `/tickets/similar?text=` | 相似进行中工单（防重复） |
| POST | `/tickets/from-message` | AI 回答转工单 |
| GET / PATCH | `/tickets/{id}` | 工单详情（含时间线）/ 更新优先级、处理人 |
| POST | `/tickets/{id}/transition` | 状态流转（含流转备注） |
| GET | `/tickets/{id}/events` | 工单事件时间线 |

---

## 评测与测试

**后端测试（32 项，全部通过）**：

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
# 覆盖：切片与 Markdown 分节、混合检索与 Rerank、相关性门控、
#       知识库/文档/问答/SSE/会话/反馈/指标 API、工单状态机与转工单、评测链路
```

**RAG 评测（13 条内部评测集：12 条可回答 + 1 条负样本）**：

```powershell
cd backend
.\.venv\Scripts\python.exe eval\run_eval.py --seed --output eval\report.md --json eval\report.json
```

| 指标 | 结果（离线摘录模式 + 本地哈希向量） |
| --- | --- |
| 检索命中率 Recall@5 | 100% |
| 检索 MRR | 1.000 |
| 引用命中率 CitationHit | 100% |
| 答案要点覆盖率 | 100% |
| 无答案问题正确拒答率 | 100% |
| 平均响应时间 | ~15 ms（不含远程 LLM 网络耗时） |

完整报告见 [backend/eval/report.md](backend/eval/report.md)，指标定义与扩展方式见 [docs/evaluation.md](docs/evaluation.md)。

> 说明：以上为离线降级模式（保证无 Key 可复现）的结果；配置真实大模型后，评测脚本会同时统计生成式回答的要点覆盖率与延迟，可直接对比离线 / 在线效果。

---

## 简历要点与代码对照

| 简历描述 | 代码位置 |
| --- | --- |
| 前端知识库管理、对话问答、工单列表；流式回答、引用来源展示、会话历史 | `frontend/src/app/knowledge`、`chat`、`tickets`；`frontend/src/lib/sse.ts`；`components/chat/*` |
| FastAPI 文档解析、切片、向量化、检索和问答接口，支持 PDF/Word/Markdown | `backend/app/api/routes/knowledge.py`、`chat.py`、`services/parsers.py`、`splitter.py`、`document_service.py` |
| LangChain 风格 RAG：向量召回 + 关键词召回 + rerank 混合检索，Prompt 模板与上下文截断 | `services/retriever.py`、`keyword_index.py`、`rerank.py`、`rag.py`、`prompts.py` |
| PostgreSQL 业务表与向量索引元数据表；Redis 缓存高频问答与会话 | `db/models.py`（`vector_index_entries`）、`services/vector_store.py`、`services/cache.py` |
| Docker Compose 本地部署脚本、接口测试用例、统一日志与异常处理 | `docker-compose.yml`、`backend/Dockerfile`、`frontend/Dockerfile`、`backend/tests/`、`core/logging.py`、`core/exceptions.py` |
| 沉淀 Prompt 模板、评测问题和常见问题排查文档 | `services/prompts.py`、`backend/eval/eval_set.jsonl`、`docs/prompt-templates.md`、`docs/troubleshooting.md` |
| 500+ 文档 / 3 秒响应 / 引用命中率提升 / 闭环试用 | 索引与检索为纯本地矩阵运算、答案缓存 + 流式首字输出；评测脚本可量化引用命中率与延迟；工单模块完成「问答 → 转工单 → 流转 → 解决」闭环 |

---

## 文档索引

- [docs/architecture.md](docs/architecture.md) — 架构设计、数据模型与关键取舍
- [docs/api.md](docs/api.md) — 接口文档与 SSE 事件协议
- [docs/prompt-templates.md](docs/prompt-templates.md) — Prompt 模板、上下文截断与降幻觉策略
- [docs/evaluation.md](docs/evaluation.md) — 评测集、指标定义与报告解读
- [docs/troubleshooting.md](docs/troubleshooting.md) — 常见问题排查手册
