"""RAG 评测脚本。

用法（在 backend 目录下执行）：
    python eval/run_eval.py --seed --output eval/report.md
    python eval/run_eval.py --dataset eval/eval_set.jsonl --output eval/report.md --no-cache

说明：
- 默认会导入 backend/data/demo_docs 中的演示文档（--seed），并在独立 SQLite 库上运行，
  避免污染开发库；
- 输出 Markdown 报告 + JSON 明细，便于在简历 / 周报中引用量化指标。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
BACKEND_DIR = EVAL_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.services.container import build_container  # noqa: E402
from app.services.evaluation import evaluate, load_dataset, render_markdown  # noqa: E402
from app.services.seed import seed_demo  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行 RAG 评测集")
    parser.add_argument("--dataset", default=str(EVAL_DIR / "eval_set.jsonl"), help="评测集 JSONL 路径")
    parser.add_argument("--output", default=str(EVAL_DIR / "report.md"), help="Markdown 报告输出路径")
    parser.add_argument("--json", default=str(EVAL_DIR / "report.json"), help="JSON 明细输出路径")
    parser.add_argument("--top-k", type=int, default=None, help="覆盖 rerank_top_n")
    parser.add_argument("--seed", action="store_true", help="先导入 demo_docs 演示文档")
    parser.add_argument("--db", default=None, help="自定义数据库 URL，默认使用临时 SQLite 文件")
    args = parser.parse_args()
    return args


async def run(args: argparse.Namespace) -> int:
    settings: Settings = get_settings()
    if args.db:
        settings.database_url = args.db
    else:
        tmp_dir = Path(tempfile.mkdtemp(prefix="kb_eval_"))
        settings.database_url = f"sqlite:///{(tmp_dir / 'eval.db').as_posix()}"
    settings.seed_demo = False
    settings.use_answer_cache = False
    settings.env = "test"

    container = build_container(settings)
    try:
        if args.seed:
            seed_demo(container)
        items = load_dataset(args.dataset)
        print(f"加载评测集 {len(items)} 条，开始评测...")
        report = await evaluate(container, items, top_k=args.top_k)

        out_md = Path(args.output)
        out_json = Path(args.json)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(render_markdown(report), encoding="utf-8")
        out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        summary = report["summary"]
        print("\n===== 评测汇总 =====")
        for key in (
            "total",
            "retrieval_hit_rate",
            "mrr",
            "citation_hit_rate",
            "answer_keyword_coverage",
            "no_answer_accuracy",
            "avg_latency_ms",
            "p95_latency_ms",
        ):
            print(f"{key:>24}: {summary.get(key)}")
        print(f"\n报告已写入: {out_md}\n明细已写入: {out_json}")
        return 0
    finally:
        container.close()


def main() -> None:
    args = parse_args()
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
