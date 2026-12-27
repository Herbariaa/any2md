"""DOCX → Markdown converter used by Word2MD.

Design goals:
- Keep block order: paragraphs and tables are emitted in the order they appear
  in the document (the previous implementation appended every table at the end).
- Preserve common structure: headings, paragraphs, bullet/numbered lists
  (including nested levels), GFM tables, inline images, hyperlinks and basic
  inline formatting (bold / italic / strikethrough / inline code).
- Be testable and safe: conversion works on bytes, uses an injectable image
  store, and never raises raw python-docx / zip exceptions to the API layer.
"""

from __future__ import annotations

import base64
import io
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph


class ConversionError(ValueError):
    """The uploaded file is not a readable .docx document."""


@dataclass
class ConversionStats:
    headings: int = 0
    paragraphs: int = 0
    list_items: int = 0
    tables: int = 0
    images: int = 0
    characters: int = 0
    warnings: list[str] = field(default_factory=list)
    pages: int = 0
    frames: int = 0
    duration_s: float = 0.0
    engine: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConversionResult:
    markdown: str
    stats: ConversionStats


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _flag(element: Any, name: str) -> bool:
    """Read an OOXML on/off property such as <w:b/> or <w:b w:val="0"/>."""
    node = element.find(qn(name))
    if node is None:
        return False
    return str(node.get(qn("w:val"), "1")).lower() not in {"0", "false", "off", "none"}


def _wrap_marker(text: str, marker: str) -> str:
    """Wrap non-whitespace content, keeping surrounding spaces outside markers."""
    if not text or not text.strip():
        return text
    match = re.match(r"^(\s*)(.*?)(\s*)$", text, re.S)
    assert match is not None
    leading, core, trailing = match.groups()
    if not core:
        return text
    return f"{leading}{marker}{core}{marker}{trailing}"


def _wrap_code(text: str) -> str:
    if not text or not text.strip():
        return text
    match = re.match(r"^(\s*)(.*?)(\s*)$", text, re.S)
    assert match is not None
    leading, core, trailing = match.groups()
    if "`" in core:
        return f"{leading}`` {core} ``{trailing}"
    return f"{leading}`{core}`{trailing}"


class _Numbering:
    """Resolve numId / ilvl to bullet vs ordered using word/numbering.xml."""

    def __init__(self, document: Document) -> None:
        self._num_to_abstract: dict[str, str] = {}
        self._abstract_levels: dict[str, dict[int, str]] = {}
        try:
            root = document.part.numbering_part.element
        except Exception:
            return
        for abstract in root.findall(qn("w:abstractNum")):
            abstract_id = abstract.get(qn("w:abstractNumId"))
            if abstract_id is None:
                continue
            levels: dict[int, str] = {}
            for level in abstract.findall(qn("w:lvl")):
                try:
                    ilvl = int(level.get(qn("w:ilvl"), "0"))
                except ValueError:
                    ilvl = 0
                fmt_node = level.find(qn("w:numFmt"))
                fmt = fmt_node.get(qn("w:val")) if fmt_node is not None else "bullet"
                levels[ilvl] = fmt or "bullet"
            self._abstract_levels[abstract_id] = levels
        for num in root.findall(qn("w:num")):
            num_id = num.get(qn("w:numId"))
            abstract_ref = num.find(qn("w:abstractNumId"))
            if num_id is not None and abstract_ref is not None:
                self._num_to_abstract[num_id] = abstract_ref.get(qn("w:val")) or ""

    def is_ordered(self, num_id: int, ilvl: int) -> bool:
        abstract_id = self._num_to_abstract.get(str(num_id))
        if abstract_id is None:
            return False
        fmt = self._abstract_levels.get(abstract_id, {}).get(ilvl, "bullet")
        return fmt not in {"bullet", "none"}


def _list_info(paragraph: Paragraph, numbering: _Numbering) -> tuple[bool, int] | None:
    """Return ``(ordered, level)`` if the paragraph is a list item."""
    p_pr = paragraph._p.pPr
    if p_pr is not None and p_pr.numPr is not None:
        num_pr = p_pr.numPr
        num_id_node = num_pr.numId
        ilvl_node = num_pr.ilvl
        if num_id_node is not None and int(num_id_node.val) != 0:
            ilvl = int(ilvl_node.val) if ilvl_node is not None else 0
            return numbering.is_ordered(int(num_id_node.val), ilvl), max(0, ilvl)

    style_name = ((paragraph.style.name if paragraph.style else "") or "").lower()
    match = re.search(r"list (bullet|number)\s*(\d+)?", style_name)
    if match is None:
        match = re.search(r"列表(项目符号|编号)\s*(\d+)?", style_name)
    if match is None:
        return None
    ordered = "number" in match.group(1) or "编号" in match.group(1)
    level = int(match.group(2)) - 1 if match.group(2) else 0
    return ordered, max(0, level)


def _heading_level(paragraph: Paragraph) -> int | None:
    style = paragraph.style
    if style is None:
        return None
    candidates = [(style.name or "").lower(), (getattr(style, "style_id", "") or "").lower()]
    for candidate in candidates:
        match = re.search(r"(?:heading|标题)\s*([1-6])", candidate)
        if match:
            return int(match.group(1))
        if candidate in {"title", "标题"}:
            return 1
        if candidate in {"subtitle", "副标题"}:
            return 2
    return None


def _is_quote(paragraph: Paragraph) -> bool:
    name = ((paragraph.style.name if paragraph.style else "") or "").lower()
    return "quote" in name or "引用" in name


class _RenderContext:
    def __init__(self, document: Document, image_store: Any) -> None:
        self.document = document
        self.image_store = image_store
        self.warnings: list[str] = []
        self.image_cache: dict[str, str] = {}
        self.image_count = 0

    def image_markdown(self, rid: str, alt_hint: str = "") -> str:
        if rid in self.image_cache:
            return self.image_cache[rid]
        try:
            rel = self.document.part.rels[rid]
        except KeyError:
            self.warnings.append(f"找不到图片关系：{rid}")
            return ""
        try:
            if getattr(rel, "is_external", False):
                url = rel.target_ref
                alt = alt_hint.strip() or "图片"
                markdown = f"![{_escape_alt(alt)}]({url})"
                self.image_cache[rid] = markdown
                self.image_count += 1
                return markdown
            part = rel.target_part
            data: bytes = part.blob
            content_type = getattr(part, "content_type", "") or "application/octet-stream"
            filename = Path(str(getattr(part, "partname", "image"))).name or "image"
        except Exception as exc:  # broken relationship / unreadable part
            self.warnings.append(f"读取图片失败：{exc}")
            return ""

        alt = alt_hint.strip() or filename or f"图片{self.image_count + 1}"
        url: str | None = None
        if self.image_store is not None:
            try:
                url = self.image_store.store(data, filename, content_type)
            except Exception as exc:
                # Do not fail the whole conversion because an image host is down.
                self.warnings.append(f"图片 {filename} 上传失败，已改为内嵌：{exc}")
                url = None
        if not url:
            if self.image_store is not None and getattr(self.image_store, "name", "") == "placeholder":
                self.warnings.append(f"图片 {filename} 未上传（placeholder 模式）")
                url = f"image-not-uploaded/{filename}"
            else:
                url = _data_uri(data, content_type)
        self.image_count += 1
        markdown = f"![{_escape_alt(alt)}]({url})"
        self.image_cache[rid] = markdown
        return markdown


def _escape_alt(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("[", "\\[").replace("]", "\\]")).strip() or "图片"


def _data_uri(data: bytes, content_type: str) -> str:
    mime = (content_type or "application/octet-stream").split(";")[0].strip() or "application/octet-stream"
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _render_run(run: Any, context: _RenderContext) -> str:
    parts: list[str] = []
    for child in run:
        name = _local(child.tag)
        if name == "t":
            parts.append(child.text or "")
        elif name == "tab":
            parts.append(" ")
        elif name in {"br", "cr"}:
            parts.append("  \n")
        elif name == "noBreakHyphen":
            parts.append("-")
        elif name == "softHyphen":
            parts.append("")
    text = "".join(parts)

    # Inline images (DrawingML and legacy VML).
    image_parts: list[str] = []
    for blip in run.findall(".//" + qn("a:blip")):
        rid = blip.get(qn("r:embed"))
        if not rid:
            continue
        doc_pr = run.find(".//" + qn("wp:docPr"))
        alt = ""
        if doc_pr is not None:
            alt = doc_pr.get("descr") or doc_pr.get("title") or ""
        markdown = context.image_markdown(rid, alt)
        if markdown:
            image_parts.append(markdown)
    for node in run.iter():
        if _local(node.tag) == "imagedata":
            rid = node.get(qn("r:id"))
            if rid:
                markdown = context.image_markdown(rid, node.get(qn("o:title")) or "")
                if markdown:
                    image_parts.append(markdown)

    if text:
        r_pr = run.find(qn("w:rPr"))
        bold = italic = strike = code = False
        if r_pr is not None:
            bold = _flag(r_pr, "w:b")
            italic = _flag(r_pr, "w:i")
            strike = _flag(r_pr, "w:strike")
            style_node = r_pr.find(qn("w:rStyle"))
            if style_node is not None:
                style_val = (style_node.get(qn("w:val")) or "").lower()
                code = "code" in style_val or "代码" in style_val
        if code:
            text = _wrap_code(text)
        if strike:
            text = _wrap_marker(text, "~~")
        if bold and italic:
            text = _wrap_marker(text, "***")
        elif bold:
            text = _wrap_marker(text, "**")
        elif italic:
            text = _wrap_marker(text, "*")
    return text + "".join(image_parts)


def _render_inline(element: Any, context: _RenderContext) -> str:
    """Render the children of a ``<w:p>`` / ``<w:hyperlink>`` in document order."""
    pieces: list[str] = []
    for child in element:
        name = _local(child.tag)
        if name == "r":
            pieces.append(_render_run(child, context))
        elif name == "hyperlink":
            inner = _render_inline(child, context)
            rid = child.get(qn("r:id"))
            url = ""
            if rid:
                try:
                    url = context.document.part.rels[rid].target_ref
                except KeyError:
                    url = ""
            anchor = child.get(qn("w:anchor"))
            if not url and anchor:
                url = f"#{anchor}"
            if url and inner.strip():
                url = url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
                pieces.append(f"[{inner}]({url})")
            else:
                pieces.append(inner)
        elif name in {"ins", "smartTag", "sdt", "sdtContent", "fldSimple", "customXml"}:
            pieces.append(_render_inline(child, context))
        elif name == "br":
            pieces.append("  \n")
        elif name == "tab":
            pieces.append(" ")
        # bookmarks, proofing marks, comments, etc. are ignored
    return "".join(pieces)


def _escape_table_cell(text: str) -> str:
    text = text.strip()
    text = text.replace("\\", "\\\\").replace("|", "\\|")
    return re.sub(r"\s*\n+\s*", "<br>", text)


def _render_table(table: Table, context: _RenderContext) -> str:
    rows = list(table.rows)
    if not rows:
        return ""
    rendered_rows: list[list[str]] = []
    for row in rows:
        cells: list[str] = []
        seen: set[int] = set()
        for cell in row.cells:
            # python-docx repeats the same _tc for horizontally merged cells.
            if id(cell._tc) in seen:
                cells.append("")
                continue
            seen.add(id(cell._tc))
            lines: list[str] = []
            for paragraph in cell.paragraphs:
                text = _render_inline(paragraph._p, context).strip()
                if text:
                    lines.append(text)
            cells.append(_escape_table_cell("<br>".join(lines)))
        rendered_rows.append(cells)
    width = max(len(row) for row in rendered_rows)
    for row in rendered_rows:
        row.extend([""] * (width - len(row)))
    header = rendered_rows[0]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * width) + " |"]
    for row in rendered_rows[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def convert_docx(source: bytes | str | Path | io.BytesIO, *, image_store: Any = None) -> ConversionResult:
    """Convert a .docx document to Markdown while preserving block order."""
    try:
        if isinstance(source, (bytes, bytearray)):
            source = io.BytesIO(source)
        document = Document(source)  # accepts path or file-like
    except Exception as exc:
        raise ConversionError("无法解析 .docx 文件：文件损坏或不是有效的 Word 文档") from exc

    context = _RenderContext(document, image_store)
    numbering = _Numbering(document)
    stats = ConversionStats()
    blocks: list[tuple[str, str]] = []

    for child in document.element.body.iterchildren():
        name = _local(child.tag)
        if name == "p":
            paragraph = Paragraph(child, document)
            text = _render_inline(paragraph._p, context).strip()
            if not text:
                continue
            list_info = _list_info(paragraph, numbering)
            if list_info is not None:
                ordered, level = list_info
                indent = "  " * min(level, 8)
                marker = "1." if ordered else "-"
                text = text.replace("\n", "\n" + indent + "  ")
                blocks.append(("list", f"{indent}{marker} {text}"))
                stats.list_items += 1
                continue
            heading = _heading_level(paragraph)
            if heading is not None:
                blocks.append(("heading", f"{'#' * heading} {text}"))
                stats.headings += 1
                continue
            if _is_quote(paragraph):
                quote_lines = "\n".join(f"> {line}".rstrip() for line in text.splitlines())
                blocks.append(("quote", quote_lines))
                stats.paragraphs += 1
                continue
            blocks.append(("paragraph", text))
            stats.paragraphs += 1
        elif name == "tbl":
            table = Table(child, document)
            markdown = _render_table(table, context)
            if markdown:
                blocks.append(("table", markdown))
                stats.tables += 1

    if not blocks:
        markdown = "# 转换结果\n\n文档内容为空或无法解析"
        stats.warnings.append("文档没有可转换的文本内容")
    else:
        chunks: list[str] = []
        previous_kind: str | None = None
        for kind, text in blocks:
            if previous_kind is None:
                chunks.append(text)
            elif previous_kind == "list" and kind == "list":
                chunks.append("\n" + text)
            else:
                chunks.append("\n\n" + text)
            previous_kind = kind
        markdown = "".join(chunks).strip() + "\n"

    stats.images = context.image_count
    stats.warnings.extend(context.warnings)
    stats.characters = len(markdown)
    return ConversionResult(markdown=markdown, stats=stats)
