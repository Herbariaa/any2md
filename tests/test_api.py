from __future__ import annotations

from fastapi.testclient import TestClient

from app import app
from tests.helpers import make_sample_docx

client = TestClient(app)
DOCX = make_sample_docx()
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["version"] == "3.0.0"
    assert data["max_upload_mb"] == 10
    assert "github_token" not in str(data).lower() or data["github_configured"] in (True, False)


def test_convert_downloads_markdown():
    response = client.post(
        "/convert",
        files={"file": ("测试文档.docx", DOCX, DOCX_MIME)},
        data={"image_mode": "inline"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert "filename*=UTF-8''" in response.headers["content-disposition"]
    assert response.headers["x-word2md-image-store"] == "inline"
    text = response.content.decode("utf-8")
    assert text.startswith("# 一级标题")
    assert "| 列1 | 列2 | 列3 |" in text
    assert "data:image/png;base64," in text


def test_convert_json_returns_stats():
    response = client.post(
        "/api/v1/convert",
        files={"file": ("demo.docx", DOCX, DOCX_MIME)},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["filename"] == "demo.md"
    assert payload["image_store"] in {"inline", "github"}
    stats = payload["stats"]
    assert stats["headings"] == 2
    assert stats["tables"] == 1
    assert stats["images"] == 1
    assert stats["list_items"] == 3
    assert "# 一级标题" in payload["markdown"]


def test_convert_placeholder_mode():
    response = client.post(
        "/api/v1/convert",
        files={"file": ("demo.docx", DOCX, DOCX_MIME)},
        data={"image_mode": "placeholder"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["image_store"] == "placeholder"
    assert "image-not-uploaded/" in payload["markdown"]
    assert payload["stats"]["warnings"]


def test_rejects_bad_inputs():
    assert client.post("/convert", files={"file": ("a.doc", b"x", "application/msword")}).status_code == 400
    assert client.post("/convert", files={"file": ("a.docx", b"not a zip", DOCX_MIME)}).status_code == 400
    assert client.post("/convert", files={"file": ("a.docx", b"", DOCX_MIME)}).status_code == 400
    bad_mode = client.post(
        "/convert",
        files={"file": ("a.docx", DOCX, DOCX_MIME)},
        data={"image_mode": "weird"},
    )
    assert bad_mode.status_code == 400
    no_file = client.post("/convert")
    assert no_file.status_code == 422
