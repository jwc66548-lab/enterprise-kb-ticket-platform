"""文本切片：Markdown 标题感知分段 + 递归字符切分（行为兼容 LangChain RecursiveCharacterTextSplitter）。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*```")

# 分隔符优先级：段落 > 换行 > 中文句末标点 > 英文句末 > 逗号 > 空格 > 硬切
DEFAULT_SEPARATORS: tuple[str, ...] = (
    "\n\n",
    "\n",
    "。",
    "！",
    "？",
    "；",
    ". ",
    "! ",
    "? ",
    "; ",
    "，",
    ", ",
    " ",
    "",
)


@dataclass
class Section:
    heading: str = ""
    content: str = ""
    page_no: int | None = None


@dataclass
class ChunkDraft:
    content: str
    section: str = ""
    page_no: int | None = None
    char_start: int = 0
    char_end: int = 0
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# 递归字符切分
# ---------------------------------------------------------------------------
def _hard_split(text: str, size: int) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def _recursive_split(text: str, separators: tuple[str, ...], chunk_size: int) -> list[str]:
    if len(text) <= chunk_size:
        return [text]
    if not separators:
        return _hard_split(text, chunk_size)

    sep, rest = separators[0], separators[1:]
    if sep == "":
        return _hard_split(text, chunk_size)
    if sep not in text:
        return _recursive_split(text, rest, chunk_size)

    raw_parts = text.split(sep)
    parts = [p + sep for p in raw_parts[:-1]] + [raw_parts[-1]]
    out: list[str] = []
    for part in parts:
        if not part:
            continue
        if len(part) <= chunk_size:
            out.append(part)
        else:
            out.extend(_recursive_split(part, rest, chunk_size))
    return out


def _merge_pieces(pieces: list[str], chunk_size: int) -> list[str]:
    merged: list[str] = []
    buf = ""
    for piece in pieces:
        if not piece:
            continue
        if not buf:
            buf = piece
        elif len(buf) + len(piece) <= chunk_size:
            buf += piece
        else:
            merged.append(buf)
            buf = piece
    if buf:
        merged.append(buf)
    return [m.strip() for m in merged if m.strip()]


def split_text(
    text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 80,
    separators: tuple[str, ...] | None = None,
) -> list[str]:
    """把长文本切分为长度约为 chunk_size、相邻块重叠 chunk_overlap 的片段。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    separators = separators or DEFAULT_SEPARATORS
    pieces = _recursive_split(text, separators, chunk_size)
    merged = _merge_pieces(pieces, chunk_size)

    overlap = max(0, min(chunk_overlap, chunk_size // 2))
    chunks: list[str] = []
    prev_raw = ""
    for idx, raw in enumerate(merged):
        if idx > 0 and overlap > 0 and prev_raw:
            tail = prev_raw[-overlap:]
            # 只在边界不是完整句子时补 overlap，避免重复大段内容
            if len(tail) + len(raw) <= chunk_size + overlap:
                candidate = tail + raw
            else:
                candidate = raw
        else:
            candidate = raw
        chunks.append(candidate.strip())
        prev_raw = raw
    return [c for c in chunks if c]


def split_with_offsets(
    text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 80,
) -> list[tuple[str, int, int]]:
    """返回 (chunk, char_start, char_end)，偏移量相对于传入 text。"""
    chunks = split_text(text, chunk_size, chunk_overlap)
    result: list[tuple[str, int, int]] = []
    cursor = 0
    for chunk in chunks:
        # 去掉 overlap 前缀后再定位，保证偏移单调递增
        core = chunk
        pos = text.find(core, cursor)
        if pos < 0:
            pos = text.find(core[: max(8, len(core) // 2)], cursor)
        if pos < 0:
            pos = cursor
        end = pos + len(core)
        result.append((chunk, pos, end))
        cursor = max(cursor, end - min(chunk_overlap, len(core) // 2))
    return result


# ---------------------------------------------------------------------------
# Markdown 结构解析（按标题分节，支持代码块跳过）
# ---------------------------------------------------------------------------
def split_markdown_sections(markdown: str) -> tuple[str, list[Section]]:
    """解析 Markdown 为 (标题, 章节列表)。章节 heading 保存标题路径，如 "报销标准 > 住宿"。"""
    text = markdown.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")

    title = ""
    stack: list[tuple[int, str]] = []
    sections: list[Section] = []
    buf: list[str] = []
    in_fence = False

    def flush() -> None:
        nonlocal buf
        content = "\n".join(buf).strip()
        if content:
            heading = " > ".join(h for _, h in stack)
            sections.append(Section(heading=heading, content=content))
        buf = []

    for line in lines:
        if FENCE_RE.match(line):
            in_fence = not in_fence
            buf.append(line)
            continue
        if not in_fence:
            match = HEADING_RE.match(line)
            if match:
                level = len(match.group(1))
                heading_text = match.group(2).strip()
                if level == 1 and not title:
                    title = heading_text
                flush()
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, heading_text))
                continue
        buf.append(line)
    flush()

    if not title:
        title = ""
    return title, sections


def build_chunk_drafts(
    title: str,
    sections: list[Section],
    chunk_size: int = 500,
    chunk_overlap: int = 80,
) -> list[ChunkDraft]:
    """把章节内容切分为带元数据（章节路径 / 页码 / 字符偏移）的 ChunkDraft。"""
    drafts: list[ChunkDraft] = []
    for section in sections:
        body = section.content.strip()
        if not body:
            continue
        # 用 "标题 > 章节" 作为 section 元数据，检索时可展示来源位置
        heading = section.heading
        if not heading:
            heading = title
        for chunk, start, end in split_with_offsets(body, chunk_size, chunk_overlap):
            if len(chunk) < 8 and drafts:
                # 过滤正文末尾孤立的小碎片
                continue
            drafts.append(
                ChunkDraft(
                    content=chunk,
                    section=heading[:250],
                    page_no=section.page_no,
                    char_start=start,
                    char_end=end,
                )
            )
    return drafts
