"""Unified format dispatcher for Any2MD."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from converter import ConversionError, ConversionResult, convert_docx
from media_engine import (
    MediaUnavailableError,
    convert_audio_to_markdown,
    convert_video_to_markdown,
)
from ocr_engine import (
    OcrUnavailableError,
    convert_image_to_markdown,
    convert_pdf_to_markdown,
)


class EngineUnavailableError(ConversionError):
    """The requested format needs an optional engine that is not installed."""


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".wma", ".opus"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv"}
DOCX_EXTENSIONS = {".docx"}
PDF_EXTENSIONS = {".pdf"}

SUPPORTED_EXTENSIONS = DOCX_EXTENSIONS | PDF_EXTENSIONS | IMAGE_EXTENSIONS | AUDIO_EXTENSIONS | VIDEO_EXTENSIONS
SUPPORTED_FORMATS = ["docx", "pdf", "image", "audio", "video"]


def format_kind(extension: str) -> str:
    ext = extension.lower()
    if ext in DOCX_EXTENSIONS:
        return "docx"
    if ext in PDF_EXTENSIONS:
        return "pdf"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    raise ConversionError(
        "不支持的文件类型：支持 .docx、.pdf、图片（png/jpg/webp/bmp/tiff/gif）、"
        "音频（mp3/wav/m4a/flac/ogg/aac）和视频（mp4/mov/mkv/webm/avi）"
    )


def convert_file(
    data: bytes,
    filename: str,
    *,
    image_store: Any = None,
    options: dict[str, Any] | None = None,
) -> tuple[ConversionResult, str]:
    """Convert bytes of a supported file to Markdown.

    Returns ``(ConversionResult, format_kind)``.
    """
    options = options or {}
    extension = Path(filename).suffix.lower()
    kind = format_kind(extension)
    try:
        if kind == "docx":
            result = convert_docx(data, image_store=image_store)
            if not result.stats.engine:
                result.stats.engine = "python-docx"
            return result, kind
        if kind == "pdf":
            markdown, stats = convert_pdf_to_markdown(data, filename)
            return ConversionResult(markdown=markdown, stats=stats), kind
        if kind == "image":
            markdown, stats = convert_image_to_markdown(data, filename)
            return ConversionResult(markdown=markdown, stats=stats), kind
        if kind == "audio":
            markdown, stats = convert_audio_to_markdown(
                data, filename, options=options.get("media")
            )
            return ConversionResult(markdown=markdown, stats=stats), kind
        if kind == "video":
            media_options = options.get("media") or {}
            markdown, stats = convert_video_to_markdown(
                data,
                filename,
                options=media_options,
                frame_interval=float(options.get("frame_interval", 5.0) or 5.0),
                max_frames=int(options.get("max_frames", 12) or 12),
            )
            return ConversionResult(markdown=markdown, stats=stats), kind
    except (OcrUnavailableError, MediaUnavailableError) as exc:
        raise EngineUnavailableError(str(exc)) from exc
    raise ConversionError(f"无法转换文件：{filename}")
