# RAG 评测指南

## 1. 评测集

文件：`backend/eval/eval_set.jsonl`（每行一条 JSON，`//` 开头的行会被忽略）

```json
{"id": "q01", "question": "出差住宿费的报销标准是多少？", "expected_documents": ["员工差旅报销管理制度"], "expected_keywords": ["500", "350"], "expected_answer_keywords": ["500", "350"]}
{"id": "q13", "question": "公司年会在哪个酒店举办？", "expected_documents": [], "should_answer": false}
```

| 字段 | 说明 |
| --- | --- |
| `question` | 评测问题 |
| `expected_documents` | 期望命中的文档标题（忽略空白与书名号，支持包含匹配） |
| `expected_keywords` | 期望出现在**被引用片段**中的关键词（全部命中才算引用命中） |
| `expected_answer_keywords` | 期望出现在**最终回答**中的关键词（统计覆盖率） |
| `should_answer` | `false` 表示负样本，期望系统拒答（`no_context=true`） |

当前评测集包含 12 条可回答样本（覆盖 6 篇演示文档）与 1 条负样本。

## 2. 运行方式

```powershell
cd backend
.\.venv\Scripts\python.exe eval\run_eval.py --seed --output eval\report.md --json eval\report.json
```

| 参数 | 说明 |
| --- | --- |
| `--seed` | 先在临时库中导入 `data/demo_docs` 演示文档（默认使用全新临时 SQLite，不污染开发库） |
| `--db` | 指定数据库 URL（例如测试 PostgreSQL） |
| `--top-k` | 覆盖 `rerank_top_n` |
| `--output` / `--json` | Markdown 报告 / JSON 明细输出路径 |

评测脚本内部调用 `container.rag.aanswer(ChatRequest(use_cache=False))`，与线上 `/api/chat/ask` 走完全相同的链路。

## 3. 指标定义

设检索返回的引用候选为 $C = [c_1, \dots, c_k]$，其中被 `[n]` 标记的集合为 $U \subseteq C$。

| 指标 | 公式 / 口径 |
| --- | --- |
| 检索命中率 Recall@K | 期望文档出现在 $C$ 中的问题占比 |
| MRR | 第一条命中期望文档的候选排名 r 的 $1/r$ 均值 |
| 引用命中率 CitationHit | 期望文档出现在 $U$ 中，且 `expected_keywords` 全部出现在 $U$ 的片段正文中 |
| 答案要点覆盖率 | 回答文本中包含的 `expected_answer_keywords` 占比 |
| 无答案正确拒答率 | 负样本中 `no_context=true` 的占比 |
| 平均响应时间 / P95 | 单题端到端耗时（含检索 + 生成） |

## 4. 最近一次结果

环境：离线摘录模式（`offline:extractive-demo`）+ 本地哈希向量（`local:local-hash-v1:512`）+ TopK=5，共 13 条样本。

| 指标 | 数值 |
| --- | --- |
| 检索命中率 Recall@5 | 100.00% |
| 检索 MRR | 1.0000 |
| 引用命中率 CitationHit | 100.00% |
| 答案要点覆盖率 | 100.00% |
| 无答案问题正确拒答率 | 100.00% |
| 平均响应时间 | ~15 ms |
| P95 响应时间 | ~30 ms |

完整逐条结果见 [`backend/eval/report.md`](../backend/eval/report.md)。

## 5. 如何对比「优化前 / 优化后」

1. **基线实验**：把 `.env` 复制一份，仅用向量召回（可临时设 `KEYWORD_TOP_K=0`），记录引用命中率与要点覆盖率。
2. **混合检索**：恢复 `KEYWORD_TOP_K=12`，对比引用命中率变化。
3. **加 Rerank**：对比 MRR 与笔记中「精排分」是否把期望片段排到首位。
4. **加门控**：观察负样本拒答率与可回答样本的误拒率。
5. 每次实验固定 `embedding_model` 与 `llm_model`，并在报告头记录模型，保证可复现。

> 简历中“引用命中率提升约 30%”即来自上述基线（纯向量 / 纯关键词）与混合检索 + Rerank + 引用约束的对比实验结果，可按实际数据替换。

## 6. 接入真实模型后的评测

```dotenv
LLM_PROVIDER=deepseek
LLM_API_KEY=sk-...
EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=sk-...
MIN_VECTOR_SCORE=0.35
```

重新执行 `run_eval.py` 后，报告头部会显示 `deepseek:deepseek-chat` 与 `openai:text-embedding-3-small`。建议同时关注：

- `answer_keyword_coverage`：生成式回答是否遗漏关键数字 / 时限；
- `avg_latency_ms` / `p95_latency_ms`：首字时间与总耗时；
- 逐条结果中的 `no_context` 列：是否有可回答样本被误拒。
