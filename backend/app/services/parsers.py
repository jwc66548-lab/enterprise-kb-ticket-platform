"""多格式文档解析：PDF / Word(docx) / Markdown / TXT → 章节化纯文本。"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from app.core.exceptions import ValidationError
from app.services.splitter import Section, split_markdown_sections

logger = logging.getLogger("app.parsers")

_HEADING_STYLE_RE = re.compile(r"^(Heading|标题)\s*(\d)", re.IGNORECASE)


@dataclass
class ParsedDocument:
    title: str
    sections: list[Section]
    file_type: str


def _read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _parse_markdown(path: Path, fallback_title: str) -> ParsedDocument:
    text = _read_text_file(path)
    title, sections = split_markdown_sections(text)
    # 纯 TXT 内容没有标题结构时，正文整体作为一个章节
    if not sections and text.strip():
        sections = [Section(heading="", content=text.strip())]
    return ParsedDocument(title=title or fallback_title, sections=sections, file_type="md")


def _parse_text(path: Path, fallback_title: str) -> ParsedDocument:
    text = _read_text_file(path).strip()
    return ParsedDocument(
        title=fallback_title,
        sections=[Section(heading="", content=text)] if text else [],
        file_type="txt",
    )


def _parse_pdf(path: Path, fallback_title: str) -> ParsedDocument:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - 依赖缺失
        raise ValidationError("解析 PDF 需要安装 pypdf：pip install pypdf") from exc

    reader = PdfReader(str(path))
    title = fallback_title
    if reader.metadata and getattr(reader.metadata, "title", None):
        title = str(reader.metadata.title).strip() or fallback_title

    sections: list[Section] = []
    for page_index, page in enumerate(reader.pages, start=1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception as exc:  # 单页解析失败不影响整篇文档
            logger.warning("PDF 第 %s 页解析失败: %s", page_index, exc)
            continue
        if not text:
            continue
        # PDF 无标题层级信息：按页分节，交由切片器切入
        sections.append(Section(heading=f"第 {page_index} 页", content=text, page_no=page_index))
    return ParsedDocument(title=title, sections=sections, file_type="pdf")


def _parse_docx(path: Path, fallback_title: str) -> ParsedDocument:
    try:
        from docx import Document as DocxDocument
    except ImportError as exc:  # pragma: no cover - 依赖缺失
        raise ValidationError("解析 Word 文档需要安装 python-docx：pip install python-docx") from exc

    docx = DocxDocument(str(path))
    title = fallback_title
    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf
        content = "\n".join(x for x in buf if x.strip()).strip()
        if content:
            sections.append(Section(heading=" > ".join(h for _, h in stack), content=content))
        buf = []

    for para in docx.paragraphs:
        text = (para.text or "").strip()
        if not text:
            continue
        style = (para.style.name if para.style is not None else "") or ""
        match = _HEADING_STYLE_RE.match(style) or (style.lower() == "title" and re.match(r"^(Title|标题)$", style, re.IGNORECASE))
        if match:
            level = int(match.group(2)) if match.groups() and match.group(2) else 1
            if level == 1 and not title_initialized(title, fallback_title, sections):
                title = text
            flush()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, text))
            continue
        buf.append(text)
    flush()

    # 表格内容：按行拼接后作为独立章节
    for table in docx.tables:
        rows = []
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            sections.append(Section(heading="表格", content="\n".join(rows)))

    return ParsedDocument(title=title, sections=sections, file_type="docx")


def title_initialized(title: str, fallback_title: str, sections: list[Section]) -> bool:
    """判断文档标题是否已经由正文一级标题确定。"""
    return title != fallback_title or bool(sections)


def parse_document(path: Path, filename: str, fallback_title: str | None = None) -> ParsedDocument:
    suffix = Path(filename).suffix.lower()
    stem = Path(filename).stem or filename
    title = fallback_title or stem

    if suffix in (".md", ".markdown"):
        return _parse_markdown(path, title)
    if suffix == ".txt":
        return _parse_text(path, title)
    if suffix == ".pdf":
        return _parse_pdf(path, title)
    if suffix == ".docx":
        return _parse_docx(path, title)
    raise ValidationError(f"暂不支持的文件类型: {suffix or '未知'}")
