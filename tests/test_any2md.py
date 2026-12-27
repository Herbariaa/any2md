from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import cli
import media_engine
import ocr_engine
from app import app
from dispatcher import EngineUnavailableError, convert_file
from tests.helpers import make_sample_docx

client = TestClient(app)

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def make_text_pdf(text: str = "Any2MD PDF extraction test content") -> bytes:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=14)
    data = doc.tobytes()
    doc.close()
    return data


def make_blank_pdf() -> bytes:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def test_dispatcher_routes_docx():
    result, kind = convert_file(make_sample_docx(), "demo.docx")
    assert kind == "docx"
    assert "# 一级标题" in result.markdown
    assert result.stats.engine == "python-docx"


def test_pdf_text_layer_to_markdown():
    result, kind = convert_file(make_text_pdf(), "report.pdf")
    assert kind == "pdf"
    assert "# report" in result.markdown
    assert "Any2MD PDF extraction test content" in result.markdown
    assert result.stats.pages == 1
    assert "OCR 0 页" in result.stats.engine


def test_scanned_pdf_page_uses_ocr(monkeypatch):
    monkeypatch.setattr(ocr_engine, "ocr_image_bytes", lambda data: "扫描页 OCR 识别文本")
    result, kind = convert_file(make_blank_pdf(), "scan.pdf")
    assert kind == "pdf"
    assert "扫描页 OCR 识别文本" in result.markdown
    assert "OCR 1 页" in result.stats.engine


def test_image_ocr(monkeypatch):
    monkeypatch.setattr(ocr_engine, "ocr_image_bytes", lambda data: "图片里的文字\n第二行")
    result, kind = convert_file(PNG_1X1, "photo.png")
    assert kind == "image"
    assert "# 图片文字识别：photo" in result.markdown
    assert "图片里的文字" in result.markdown
    assert result.stats.images == 1


def test_audio_conversion_with_fake_transcriber():
    def fake_transcribe(path, options):
        return {
            "text": "这是一段测试语音。",
            "segments": [{"start": 0.0, "end": 2.5, "text": "这是一段测试语音。"}],
            "duration": 2.5,
            "language": "zh",
            "model": "fake-small",
        }

    markdown, stats = media_engine.convert_audio_to_markdown(
        b"fake-audio", "meeting.mp3", transcribe_fn=fake_transcribe
    )
    assert "# 语音转写：meeting" in markdown
    assert "这是一段测试语音。" in markdown
    assert "[00:00–00:02] 这是一段测试语音。" in markdown
    assert stats.duration_s == 2.5
    assert "fake-small" in stats.engine


def test_video_conversion_with_fakes(monkeypatch, tmp_path):
    monkeypatch.setattr(media_engine, "is_ffmpeg_available", lambda: True)
    monkeypatch.setattr(media_engine, "_probe_duration", lambda path: 12.0)
    monkeypatch.setattr(media_engine, "_extract_audio", lambda path, workdir: Path(path))
    monkeypatch.setattr(
        media_engine,
        "_extract_frames",
        lambda video_path, duration, interval, max_frames, workdir: [
            (0.0, PNG_1X1),
            (5.0, PNG_1X1),
        ],
    )

    def fake_transcribe(path, options):
        return {
            "text": "视频里的语音",
            "segments": [{"start": 0.0, "end": 3.0, "text": "视频里的语音"}],
            "duration": 12.0,
            "language": "zh",
            "model": "fake",
        }

    markdown, stats = media_engine.convert_video_to_markdown(
        b"fake-video",
        "demo.mp4",
        transcribe_fn=fake_transcribe,
        ocr_fn=lambda data: "画面文字",
    )
    assert "# 视频转写：demo" in markdown
    assert "视频里的语音" in markdown
    assert "画面文字" in markdown
    assert "00:05" in markdown
    assert stats.frames == 2
    assert stats.duration_s == 12.0


def test_video_requires_ffmpeg(monkeypatch):
    monkeypatch.setattr(media_engine, "is_ffmpeg_available", lambda: False)
    with pytest.raises(EngineUnavailableError):
        convert_file(b"x", "clip.mp4")


def test_health_lists_formats_and_capabilities():
    data = client.get("/health").json()
    assert data["name"] == "Any2MD"
    assert data["version"] == "0.4.0"
    assert set(data["formats"]) == {"docx", "pdf", "image", "audio", "video"}
    assert set(data["capabilities"]) == {"docx", "pdf", "ocr", "asr", "ffmpeg"}
    assert data["max_upload_mb"] == 100


def test_pdf_api_upload():
    response = client.post(
        "/api/v1/convert",
        files={"file": ("report.pdf", make_text_pdf(), "application/pdf")},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["format"] == "pdf"
    assert payload["filename"] == "report.md"
    assert "Any2MD PDF extraction test content" in payload["markdown"]
    assert payload["stats"]["pages"] == 1


def test_unsupported_extension_rejected():
    response = client.post("/api/v1/convert", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert response.status_code == 400


def test_cli_info_and_convert(tmp_path):
    assert cli.main(["info"]) == 0
    source = tmp_path / "report.pdf"
    source.write_bytes(make_text_pdf("CLI PDF conversion"))
    output = tmp_path / "out.md"
    assert cli.main(["convert", str(source), "-o", str(output), "--image-mode", "inline"]) == 0
    assert output.exists()
    assert "CLI PDF conversion" in output.read_text(encoding="utf-8")
