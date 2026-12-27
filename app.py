"""Word2MD — FastAPI service that converts .docx documents to Markdown."""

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

from converter import ConversionError, convert_docx
from image_store import ImageStoreConfigError, build_image_store

APP_VERSION = "3.0.0"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
IMAGE_MODES = {"auto", "github", "inline", "placeholder"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("word2md")

app = FastAPI(
    title="Word2MD",
    version=APP_VERSION,
    description="Convert .docx documents to structured Markdown (headings, lists, tables, images, links).",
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


async def _read_docx(file: UploadFile) -> tuple[bytes, str]:
    filename = Path(file.filename or "document.docx").name
    if not filename.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="只支持 .docx 格式的文件")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="上传的文件为空")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件大小不能超过 10MB")
    if not zipfile.is_zipfile(io.BytesIO(content)):
        raise HTTPException(status_code=400, detail="无法解析 .docx 文件：不是有效的 Word 文档")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = set(archive.namelist())
    if "word/document.xml" not in names or "[Content_Types].xml" not in names:
        raise HTTPException(status_code=400, detail="无法解析 .docx 文件：缺少文档主体")
    return content, filename


def _convert(content: bytes, image_mode: str | None):
    try:
        store = build_image_store(_resolve_mode(image_mode))
    except ImageStoreConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        return convert_docx(content, image_store=store), store.name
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
            "<h1>Word2MD</h1><p>服务运行正常。请使用 POST /convert 或 POST /api/v1/convert。</p>"
            "<p><a href='/health'>健康检查</a> · <a href='/docs'>API 文档</a></p></body></html>"
        )
    )


@app.get("/health")
async def health() -> dict[str, object]:
    token = (os.getenv("GITHUB_TOKEN") or "").strip()
    repo = (os.getenv("GITHUB_REPO") or "").strip()
    return {
        "status": "healthy",
        "version": APP_VERSION,
        "image_storage": (os.getenv("IMAGE_STORAGE") or "auto").strip().lower(),
        "github_configured": bool(token and repo),
        "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
    }


@app.post("/convert")
async def convert_docx_file(
    file: UploadFile = File(...),
    image_mode: str | None = Form(default=None),
):
    """Convert a .docx upload and return a downloadable Markdown file."""
    content, filename = await _read_docx(file)
    result, store_name = await run_in_threadpool(_convert, content, image_mode)
    download_name = Path(filename).stem + ".md"
    headers = {
        "Content-Disposition": f"attachment; filename=\"converted.md\"; filename*=UTF-8''{quote(download_name)}",
        "X-Word2MD-Image-Store": store_name,
    }
    logger.info(
        "converted %s: %d chars, %d tables, %d images, store=%s, warnings=%d",
        filename,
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
async def convert_docx_json(
    file: UploadFile = File(...),
    image_mode: str | None = Form(default=None),
) -> dict[str, object]:
    """Convert a .docx upload and return Markdown plus structure statistics as JSON."""
    content, filename = await _read_docx(file)
    result, store_name = await run_in_threadpool(_convert, content, image_mode)
    logger.info(
        "converted(json) %s: %d chars, %d tables, %d images, store=%s",
        filename,
        result.stats.characters,
        result.stats.tables,
        result.stats.images,
        store_name,
    )
    return {
        "filename": Path(filename).stem + ".md",
        "markdown": result.markdown,
        "image_store": store_name,
        "stats": result.stats.to_dict(),
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
