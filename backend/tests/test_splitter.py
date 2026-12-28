"""切片与 Markdown 分节测试。"""

from __future__ import annotations

from app.services.splitter import build_chunk_drafts, split_markdown_sections, split_text, split_with_offsets
from app.services.text import estimate_tokens, normalize_question, tokenize


def test_split_text_respects_size_and_overlap():
    text = "。".join(f"第{i}条规定：员工出差应提前提交申请并保留票据" for i in range(60))
    chunks = split_text(text, chunk_size=120, chunk_overlap=20)
    assert len(chunks) > 1
    assert all(len(c) <= 140 for c in chunks)
    assert all(c.strip() for c in chunks)
    # 相邻块之间应存在重叠内容
    assert any(chunks[i][-20:] in chunks[i + 1] for i in range(len(chunks) - 1))


def test_split_text_short_text_returns_single_chunk():
    assert split_text("很短的一段话。", chunk_size=200, chunk_overlap=20) == ["很短的一段话。"]


def test_split_with_offsets_monotonic():
    text = "第一段内容比较长，需要被切分。" * 20
    pieces = split_with_offsets(text, chunk_size=80, chunk_overlap=10)
    assert len(pieces) > 1
    starts = [start for _, start, _ in pieces]
    assert starts == sorted(starts)
    assert all(end > start for _, start, end in pieces)


def test_markdown_sections_heading_path():
    markdown = """# 标题

前言内容。

## 第一节

内容 A。

### 子节

内容 B。

## 第二节

内容 C。
"""
    title, sections = split_markdown_sections(markdown)
    assert title == "标题"
    headings = [s.heading for s in sections]
    assert "标题" in headings
    assert "标题 > 第一节" in headings
    assert "标题 > 第一节 > 子节" in headings
    assert "标题 > 第二节" in headings


def test_markdown_code_fence_ignores_heading():
    markdown = """# 部署手册

## 示例

```bash
# 这是注释，不是标题
echo hello
```

结束。
"""
    _title, sections = split_markdown_sections(markdown)
    headings = [s.heading for s in sections]
    assert headings == ["部署手册 > 示例"]
    assert "# 这是注释" in sections[0].content


def test_build_chunk_drafts_metadata():
    markdown = "# 制度\n\n## 报销标准\n\n" + "住宿费上限 500 元。" * 40
    title, sections = split_markdown_sections(markdown)
    drafts = build_chunk_drafts(title, sections, chunk_size=100, chunk_overlap=20)
    assert len(drafts) >= 2
    assert all(d.section == "制度 > 报销标准" for d in drafts)
    assert all(d.char_end > d.char_start for d in drafts)


def test_tokenize_and_normalize():
    tokens = tokenize("VPN 连接失败怎么办？")
    assert "vpn" in tokens
    assert "连接" in tokens
    assert normalize_question("  VPN 怎么连？ ") == "vpn怎么连"
    assert estimate_tokens("退款审核通过后 3 至 7 个工作日到账") > 5
