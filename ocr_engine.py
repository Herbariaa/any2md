"""PDF and image → Markdown with optional local OCR (RapidOCR).

OCR is lazy-loaded so the service still starts on machines where the OCR extra
is not installed.  PDFs with an extractable text layer are converted directly;
pages with little/no text are rendered to images and OCR'd.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from converter import ConversionError, ConversionStats

OCR_MIN_TEXT_CHARS = 10


class OcrUnavailableError(RuntimeError):
    """Raised when OCR / PDF dependencies are not installed."""


_ocr_engine: Any = None


def is_ocr_available() -> bool:
    try:
        import pymupdf  # noqa: F401
        import rapidocr_onnxruntime  # noqa: F401
    except Exception:
        return False
    return True


def is_pdf_available() -> bool:
    try:
        import pymupdf  # noqa: F401
    except Exception:
        return False
    return True


def _get_ocr_engine() -> Any:
    global _ocr_engine
    if _ocr_engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except Exception as exc:  # optional dependency
            raise OcrUnavailableError(
                "OCR 引擎不可用：请安装 rapidocr-onnxruntime 与 pillow（pip install -e '.[ocr]'）"
            ) from exc
        _ocr_engine = RapidOCR()
    return _ocr_engine


def _image_to_array(data: bytes) -> Any:
    try:
        from PIL import Image
        import numpy as np
    except Exception as exc:
        raise OcrUnavailableError("图片读取需要 pillow 与 numpy") from exc
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception as exc:
        raise ConversionError("无法解析图片：文件损坏或格式不受支持") from exc
    return np.asarray(image)


def ocr_image_bytes(data: bytes) -> str:
    """Run OCR on raw image bytes and return recognised lines in reading order."""
    array = _image_to_array(data)
    engine = _get_ocr_engine()
    try:
        result, _ = engine(array)
    except Exception as exc:
        raise ConversionError(f"图片 OCR 失败：{exc}") from exc
    if not result:
        return ""
    lines: list[str] = []
    for item in result:
        if isinstance(item, (list, tuple)) and len(item) > 1:
            text = str(item[1]).strip()
            if text:
                lines.append(text)
    return "\n".join(lines)


def convert_image_to_markdown(data: bytes, filename: str) -> tuple[str, ConversionStats]:
    text = ocr_image_bytes(data).strip()
    stem = Path(filename).stem or "image"
    markdown = f"# 图片文字识别：{stem}\n\n{text or '未识别到文字。'}\n"
    stats = ConversionStats(
        headings=1,
        paragraphs=1 if text else 0,
        images=1,
        characters=len(markdown),
        engine="RapidOCR",
    )
    if not text:
        stats.warnings.append("图片中没有识别到文字")
    return markdown, stats


def convert_pdf_to_markdown(
    data: bytes,
    filename: str,
    *,
    dpi: int = 150,
    max_ocr_pages: int = 30,
    ocr_page: Any = None,
) -> tuple[str, ConversionStats]:
    """Convert a PDF: text layer first, OCR fallback for scanned pages.

    ``ocr_page`` is an injectable callback ``(png_bytes) -> str`` used by tests.
    """
    try:
        import pymupdf
    except Exception as exc:  # optional dependency
        raise OcrUnavailableError("PDF 解析需要 pymupdf（pip install -e '.[ocr]'）") from exc
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ConversionError("无法解析 PDF：文件损坏或不是有效的 PDF 文档") from exc
    if getattr(document, "needs_pass", False):
        document.close()
        raise ConversionError("PDF 已加密，请先解除密码后再上传")
    page_count = len(document)
    metadata = document.metadata or {}
    title = str(metadata.get("title") or "").strip() or Path(filename).stem or "PDF 文档"
    sections: list[str] = []
    warnings: list[str] = []
    ocr_pages = 0
    text_pages = 0
    ocr_fn = ocr_page or ocr_image_bytes
    try:
        for index, page in enumerate(document, 1):
            text = page.get_text("text").strip()
            if len(text) < OCR_MIN_TEXT_CHARS:
                if ocr_pages >= max_ocr_pages:
                    warnings.append(f"第 {index} 页无文本层，超过 OCR 页数上限 {max_ocr_pages}，已跳过 OCR")
                else:
                    try:
                        png = page.get_pixmap(dpi=dpi).tobytes("png")
                        ocr_text = ocr_fn(png).strip()
                        ocr_pages += 1
                        if len(ocr_text) > len(text):
                            text = ocr_text
                    except OcrUnavailableError as exc:
                        warnings.append(f"第 {index} 页无文本层，OCR 不可用：{exc}")
                    except Exception as exc:
                        warnings.append(f"第 {index} 页 OCR 失败：{exc}")
            else:
                text_pages += 1
            if text.strip():
                sections.append(f"## 第 {index} 页\n\n{text.strip()}")
    finally:
        document.close()

    body = "\n\n".join(sections) if sections else "文档中没有可提取的文本。"
    markdown = f"# {title}\n\n{body}\n"
    stats = ConversionStats(
        headings=1 + len(sections),
        paragraphs=len(sections),
        characters=len(markdown),
        pages=page_count,
        warnings=warnings,
        engine=f"pymupdf + RapidOCR（OCR {ocr_pages} 页，文本层 {text_pages} 页）",
    )
    if not sections:
        stats.warnings.append("PDF 中没有可提取的文本")
    return markdown, stats
