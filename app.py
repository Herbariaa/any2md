"""Any2MD — FastAPI service converting documents, images, audio and video to Markdown."""

from __future__ import annotations

import io
import logging
import os
import zipfile
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
from starlette.concurrency import run_in_threadpool

from converter import ConversionError
from dispatcher import (
    SUPPORTED_EXTENSIONS,
    SUPPORTED_FORMATS,
    EngineUnavailableError,
    convert_file,
    format_kind,
)
from image_store import ImageStoreConfigError, build_image_store
from media_engine import is_asr_available, is_ffmpeg_available
from ocr_engine import is_ocr_available, is_pdf_available

APP_VERSION = "0.4.0"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
IMAGE_MODES = {"auto", "github", "inline", "placeholder"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("any2md")

app = FastAPI(
    title="Any2MD",
    version=APP_VERSION,
    description="Convert DOCX, PDF, images, audio and video to structured Markdown.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _resolve_mode(mode: str | None) -> str | None:
    if mode is None or not mode.strip():
        return None
    normalized = mode.strip().lower()
    if normalized not in IMAGE_MODES:
        raise HTTPException(status_code=400, detail="image_mode 只支持 auto、github、inline、placeholder")
    return normalized


def _capabilities() -> dict[str, bool]:
    return {
        "docx": True,
        "pdf": is_pdf_available(),
        "ocr": is_ocr_available(),
        "asr": is_asr_available(),
        "ffmpeg": is_ffmpeg_available(),
    }


async def _read_upload(file: UploadFile) -> tuple[bytes, str, str]:
    filename = Path(file.filename or "document").name
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="只支持 .docx、.pdf、图片（png/jpg/webp/bmp/tiff/gif）、音频（mp3/wav/m4a/flac/ogg/aac）和视频（mp4/mov/mkv/webm/avi）",
        )
    try:
        kind = format_kind(extension)
    except ConversionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="上传的文件为空")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件大小不能超过 100MB")
    if kind == "docx":
        if not zipfile.is_zipfile(io.BytesIO(content)):
            raise HTTPException(status_code=400, detail="无法解析 .docx 文件：不是有效的 Word 文档")
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
        if "word/document.xml" not in names or "[Content_Types].xml" not in names:
            raise HTTPException(status_code=400, detail="无法解析 .docx 文件：缺少文档主体")
    return content, filename, kind


def _convert(
    content: bytes,
    filename: str,
    *,
    image_mode: str | None = None,
    options: dict | None = None,
):
    try:
        store = build_image_store(_resolve_mode(image_mode))
    except ImageStoreConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        result, kind = convert_file(content, filename, image_store=store, options=options or {})
        return result, kind, store.name
    except EngineUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ConversionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/")
async def root() -> HTMLResponse:
    """Serve the bundled single-page frontend."""
    candidates = [
        Path(__file__).resolve().parent / "static" / "index.html",
        Path("/app/static/index.html"),
        Path("static/index.html"),
    ]
    for path in candidates:
        if path.is_file():
            return HTMLResponse(content=path.read_text(encoding="utf-8"))
    return HTMLResponse(
        content=(
            "<html><body style='font-family:sans-serif;text-align:center;padding:50px'>"
            "<h1>Any2MD</h1><p>服务运行正常。请使用 POST /convert 或 POST /api/v1/convert。</p>"
            "<p><a href='/health'>健康检查</a> · <a href='/docs'>API 文档</a></p></body></html>"
        )
    )


@app.get("/health")
async def health() -> dict[str, object]:
    token = (os.getenv("GITHUB_TOKEN") or "").strip()
    repo = (os.getenv("GITHUB_REPO") or "").strip()
    return {
        "status": "healthy",
        "name": "Any2MD",
        "version": APP_VERSION,
        "formats": SUPPORTED_FORMATS,
        "capabilities": _capabilities(),
        "image_storage": (os.getenv("IMAGE_STORAGE") or "auto").strip().lower(),
        "github_configured": bool(token and repo),
        "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
    }


@app.post("/convert")
async def convert_file_download(
    file: UploadFile = File(...),
    image_mode: str | None = Form(default=None),
    frame_interval: float | None = Form(default=None),
    max_frames: int | None = Form(default=None),
    language: str | None = Form(default=None),
    whisper_model: str | None = Form(default=None),
):
    """Convert an upload and return a downloadable Markdown file."""
    content, filename, _ = await _read_upload(file)
    options = {
        "frame_interval": frame_interval or 5.0,
        "max_frames": max_frames or 12,
        "media": {"language": language or "", "whisper_model": whisper_model or ""},
    }
    result, kind, store_name = await run_in_threadpool(
        _convert, content, filename, image_mode=image_mode, options=options
    )
    download_name = Path(filename).stem + ".md"
    headers = {
        "Content-Disposition": f"attachment; filename=\"converted.md\"; filename*=UTF-8''{quote(download_name)}",
        "X-Any2MD-Format": kind,
        "X-Any2MD-Image-Store": store_name,
        "X-Any2MD-Engine": quote(result.stats.engine or ""),
    }
    logger.info(
        "converted %s (%s): %d chars, %d tables, %d images, store=%s, warnings=%d",
        filename,
        kind,
        result.stats.characters,
        result.stats.tables,
        result.stats.images,
        store_name,
        len(result.stats.warnings),
    )
    return Response(
        content=result.markdown.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers=headers,
    )


@app.post("/api/v1/convert")
async def convert_file_json(
    file: UploadFile = File(...),
    image_mode: str | None = Form(default=None),
    frame_interval: float | None = Form(default=None),
    max_frames: int | None = Form(default=None),
    language: str | None = Form(default=None),
    whisper_model: str | None = Form(default=None),
) -> dict[str, object]:
    """Convert an upload and return Markdown plus structure statistics as JSON."""
    content, filename, _ = await _read_upload(file)
    options = {
        "frame_interval": frame_interval or 5.0,
        "max_frames": max_frames or 12,
        "media": {"language": language or "", "whisper_model": whisper_model or ""},
    }
    result, kind, store_name = await run_in_threadpool(
        _convert, content, filename, image_mode=image_mode, options=options
    )
    logger.info(
        "converted(json) %s (%s): %d chars, warnings=%d",
        filename,
        kind,
        result.stats.characters,
        len(result.stats.warnings),
    )
    return {
        "filename": Path(filename).stem + ".md",
        "format": kind,
        "markdown": result.markdown,
        "image_store": store_name,
        "stats": result.stats.to_dict(),
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
