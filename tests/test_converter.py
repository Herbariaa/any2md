from __future__ import annotations

import base64

import pytest

from converter import ConversionError, convert_docx
from image_store import (
    GitHubImageStore,
    ImageStoreConfigError,
    InlineImageStore,
    PlaceholderImageStore,
    build_image_store,
)
from tests.helpers import make_sample_docx


def test_conversion_preserves_structure_order_and_formatting():
    result = convert_docx(make_sample_docx(), image_store=InlineImageStore())
    md = result.markdown

    assert md.startswith("# 一级标题\n\n## 二级标题")
    assert "**粗体**" in md and "*斜体*" in md and "~~删除线~~" in md
    assert "[示例链接](https://example.com/a%20b)" in md
    assert "- 第一项\n  - 子项\n1. 编号一" in md
    assert "| 列1 | 列2 | 列3 |" in md
    assert "a\\|b" in md and "c<br>d" in md
    # tables must stay between the surrounding paragraphs
    assert md.index("表格前的段落") < md.index("| 列1 |") < md.index("表格后的段落")
    # inline image is embedded before the final paragraph
    assert "![image" in md or "![" in md
    assert "data:image/png;base64," in md
    assert md.index("图片前的段落") < md.index("data:image/png;base64,") < md.index("结尾段落")

    stats = result.stats
    assert stats.headings == 2
    assert stats.list_items == 3
    assert stats.tables == 1
    assert stats.images == 1
    assert stats.characters == len(md)
    assert stats.warnings == []


def test_placeholder_store_marks_image_and_adds_warning():
    result = convert_docx(make_sample_docx(), image_store=PlaceholderImageStore())
    assert "image-not-uploaded/" in result.markdown
    assert any("placeholder" in w for w in result.stats.warnings)
    assert result.stats.images == 1


def test_failing_image_store_falls_back_to_inline_without_failing_document():
    class BrokenStore:
        name = "broken"

        def store(self, data, filename, content_type="application/octet-stream"):
            raise RuntimeError("upload service down")

    result = convert_docx(make_sample_docx(), image_store=BrokenStore())
    assert "data:image/png;base64," in result.markdown
    assert any("上传失败" in w for w in result.stats.warnings)


def test_empty_document_returns_placeholder_text():
    from docx import Document
    import io

    doc = Document()
    buf = io.BytesIO()
    doc.save(buf)
    result = convert_docx(buf.getvalue(), image_store=InlineImageStore())
    assert "文档内容为空" in result.markdown
    assert result.stats.warnings


def test_invalid_docx_raises_conversion_error():
    with pytest.raises(ConversionError):
        convert_docx(b"not a zip file")
    with pytest.raises(ConversionError):
        convert_docx(b"PK\x03\x04 broken")


def test_build_image_store_modes():
    assert isinstance(build_image_store("inline", env={}), InlineImageStore)
    assert isinstance(build_image_store("placeholder", env={}), PlaceholderImageStore)
    assert isinstance(build_image_store("auto", env={}), InlineImageStore)
    store = build_image_store("auto", env={"GITHUB_TOKEN": "t", "GITHUB_REPO": "a/b"})
    assert isinstance(store, GitHubImageStore)
    with pytest.raises(ImageStoreConfigError):
        build_image_store("github", env={})
    with pytest.raises(ImageStoreConfigError):
        build_image_store("unknown", env={})


class _Response:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


class _FakeSession:
    def __init__(self) -> None:
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append(("GET", url))
        return _Response(404)

    def put(self, url, json=None, headers=None, timeout=None):
        self.calls.append(("PUT", url, json))
        return _Response(201)


def test_github_store_uses_content_hash_branch_and_cdn_url():
    session = _FakeSession()
    store = GitHubImageStore(token="tok", repo="owner/repo", branch="dev", session=session)
    url = store.store(b"hello-image", "my image.png", "image/png")
    digest = __import__("hashlib").sha256(b"hello-image").hexdigest()[:16]
    assert url == f"https://cdn.jsdelivr.net/gh/owner/repo@dev/images/{digest}_my_image.png"
    put_call = [c for c in session.calls if c[0] == "PUT"][0]
    assert put_call[1].endswith(f"/contents/images/{digest}_my_image.png")
    assert put_call[2]["branch"] == "dev"
    assert base64.b64decode(put_call[2]["content"]) == b"hello-image"
