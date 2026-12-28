# 常见问题排查手册

## 1. 启动与依赖

### 后端启动报 `ModuleNotFoundError: No module named 'app'`

需在 `backend` 目录下启动：

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

### 端口被占用（8000 / 3000）

```powershell
netstat -ano | findstr :8000
taskkill /PID <PID> /F
```

或启动时换端口：`uvicorn app.main:app --port 8001`，同时修改 `frontend/.env.local` 里的 `NEXT_PUBLIC_API_BASE`。

### 前端页面提示「无法连接后端服务」

1. 访问 `http://localhost:8000/api/health` 确认后端已启动；
2. 确认 `NEXT_PUBLIC_API_BASE` 指向正确地址。该变量在**构建时内联**，修改后需要重启 `npm run dev` 或重新 `docker compose build frontend`；
3. 若浏览器控制台报 CORS，检查后端 `CORS_ORIGINS` 是否包含前端地址（默认已包含 `http://localhost:3000` 与 `http://127.0.0.1:3000`）。

## 2. 文档上传与解析

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 上传返回 `rejected: 不支持的文件类型` | 扩展名不在 `ALLOWED_EXTENSIONS` | 另存为 `.pdf / .docx / .md / .txt` 后重新上传 |
| `文件超过 20MB 上限` | 超过 `MAX_UPLOAD_MB` | 拆分文档或调大 `MAX_UPLOAD_MB` |
| 上传后进入 `duplicated` | 同知识库已存在相同 `sha256` 的成功文档 | 如需重新处理，使用「重建索引」 |
| 文档状态一直是 `processing` | 后台任务异常终止 / 进程被重启 | 查看后端日志中的 `app.documents` 错误；点击「重建索引」重试 |
| 状态 `failed`，`error_message` 为「文档解析后没有可用文本内容」 | 扫描版 PDF 无文字层 | 先做 OCR 再上传；或改为上传可复制文本的 PDF |
| 状态 `failed`，提示需要安装 `pypdf` / `python-docx` | 依赖缺失 | `pip install -r requirements.txt` |
| Markdown 标题没被识别为章节 | 标题 `#` 后缺少空格 | 写成 `## 一、报销标准`（`#` 与文字之间必须有空格） |

## 3. 检索与问答

### 明明有相关文档，却回答「知识库中暂未找到相关内容」

按以下顺序排查：

1. 调 `POST /api/search`（或用知识库页面「查看片段」）看该问题是否召回；
2. 检查文档状态是否为 `ready`、`chunk_count > 0`；
3. 检查 `kb_ids`：问答页面若只勾选了部分知识库，文档不在范围内；
4. **向量模型是否切换过**：切换 embedding 模型后旧向量不参与检索，需对文档「重建索引」；
5. 相关性门控被触发：`min_query_coverage`（默认 0.25）或 `min_vector_score`（默认 0.15）过高；可适当下调，或换用与语料更匹配的 embedding；
6. 关键词口径差异：如问「住宿**标准**」而文档只写「住宿**上限**」，可依赖向量召回；本地哈希向量能力有限，建议配置真实 embedding。

### 回答里有 `[数字]`，但前端没有变成可点击引用

引用标记只有在 `sources` 返回的候选里存在同编号时才会渲染为可点击芯片。若模型输出了不存在的编号（例如只有 5 条来源却输出 `[8]`），前端按普通文本展示。

### 回答内容跑题 / 引用了过期文档

1. 在引用面板查看命中的章节与原文，确认是否过期文档仍在知识库中（维护规范：失效文档 30 天内下架）；
2. 在知识库页面删除或重建对应文档；
3. 可临时调低 `rerank_top_n`、调高 `min_query_coverage` 减少弱相关片段进入上下文。

### 相同问题第二次提问，回答明显变快且带「缓存命中」

这是预期行为：高频问答答案缓存（`ANSWER_CACHE_TTL`，默认 1 小时）。如果文档刚刚更新需要立即生效，可在知识库页面重建索引（会改变向量模型的缓存键）或等待 TTL 过期；也可在 `.env` 中设置 `USE_ANSWER_CACHE=false`。

### 界面显示「离线演示模式」

未配置 `LLM_API_KEY` 时系统自动使用 `OfflineExtractiveLLM`：回答是从命中的知识片段中抽取的原文句子，并保留 `[编号]` 引用。配置 `LLM_API_KEY`（及可选的 `LLM_BASE_URL` / `LLM_MODEL`）并重启后端即可切换为生成式回答。

## 4. 大模型与向量服务

| 现象 | 排查 |
| --- | --- |
| 流式问答返回 `大模型服务返回错误（HTTP 401）` | `LLM_API_KEY` 无效或过期；确认 `LLM_BASE_URL` 与模型匹配（DeepSeek：`https://api.deepseek.com/v1`，模型 `deepseek-chat`） |
| `大模型服务响应超时` | 网络问题或 `LLM_TIMEOUT`（默认 60s）过小；可调大后重试 |
| 向量化报错 `向量化服务不可用` | 检查 `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY`；或临时将 `EMBEDDING_PROVIDER=local` 使用离线向量 |
| 切换模型后回答质量变差且引用异常 | 新旧向量不在同一空间：对全部文档执行「重建索引」 |

## 5. 缓存与数据库

| 现象 | 处理 |
| --- | --- |
| 日志出现「Redis 不可用，降级为内存缓存」 | 检查 `REDIS_URL` 与 Redis 服务；降级后功能仍可用，只是缓存不跨进程共享 |
| 使用 PostgreSQL 启动报连接失败 | 确认数据库已启动且 `DATABASE_URL` 使用 `postgresql+psycopg://` 前缀；Docker 环境下主机名为 `db` |
| 需要重置本地数据 | 停止后端，删除 `backend/data/app.db` 与 `backend/data/uploads/`，重新执行 `python scripts/seed_demo.py` |
| 演示数据被重复导入 | 种子脚本是幂等的：同名知识库、同名文档、已有工单都会跳过 |

## 6. 工单模块

| 现象 | 说明 |
| --- | --- |
| 点击「转工单」提示「只能从助手回答创建工单」 | 只有 assistant 消息可以转工单，用户问题不能直接转 |
| 状态流转返回 422「不允许从 X 流转到 Y」 | 状态机限制，参考 `docs/api.md` 状态流转表；已解决的工单需先「重新打开」 |
| 自动分类不准确 | 自动分类基于 `ticket_service.py` 中的 `CATEGORY_RULES` 关键词规则，可在新建工单 / 详情中手动修改，或补充规则 |
| 新建工单时提示相似工单 | 基于词元 Jaccard 相似度（阈值 0.3）匹配进行中的工单，属于防重复提醒，不阻止创建 |

## 7. 测试与评测

| 现象 | 处理 |
| --- | --- |
| `pytest` 提示找不到 `tests.conftest` | 需在 `backend` 目录执行，且不要删除 `tests/__init__.py` |
| 评测集报「不是合法 JSON」 | 检查 `eval/eval_set.jsonl` 对应行是否有多余逗号或中文引号 |
| 评测脚本在 Windows 控制台中文乱码 | 仅终端显示编码问题，报告文件为 UTF-8；可执行 `chcp 65001` 或直接打开 `eval/report.md` |
| 前端 `npm run build` 报找不到模块 | 确认在 `frontend` 目录执行且已 `npm install`；修改 `NEXT_PUBLIC_API_BASE` 后需重新构建 |

## 8. 日志与定位

- 后端日志为 JSON 行，包含 `ts / level / logger / request_id / msg`；浏览器响应头 `X-Request-ID` 可用于在日志中定位一次请求的完整链路。
- 问答完成时会输出一条 `问答完成` 日志，包含 `conversation_id`、`latency_ms`、`first_token_ms`、`candidates`、`used`、`no_context`，便于排查召回 / 生成问题。
- `/api/health` 可快速确认数据库、缓存、模型与向量索引状态。
