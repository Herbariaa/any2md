"""Image storage backends for Word2MD.

The converter only needs one method: ``store(data, filename, content_type) -> url``.
Three backends are provided:

* ``github``      – upload to a GitHub repository and return a jsDelivr URL (production default)
* ``inline``      – embed the image as a data URI (useful locally / without a token)
* ``placeholder`` – do not upload; the converter writes a placeholder and a warning
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import time
from typing import Mapping, Protocol
from urllib.parse import quote

import requests


class ImageUploadError(RuntimeError):
    """Raised when an image cannot be stored."""


class ImageStoreConfigError(ValueError):
    """Raised when the requested storage backend is not configured correctly."""


class ImageStore(Protocol):
    name: str

    def store(self, data: bytes, filename: str, content_type: str = "application/octet-stream") -> str | None:
        ...


class InlineImageStore:
    """Return a data URI so the Markdown stays self-contained."""

    name = "inline"

    def store(self, data: bytes, filename: str, content_type: str = "application/octet-stream") -> str:
        mime = (content_type or "application/octet-stream").split(";")[0].strip()
        return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


class PlaceholderImageStore:
    """Do not store images; the converter writes a placeholder and a warning."""

    name = "placeholder"

    def store(self, data: bytes, filename: str, content_type: str = "application/octet-stream") -> None:
        return None


def _safe_filename(filename: str) -> str:
    name = os.path.basename(filename or "image")
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "image"
    return name[:80]


class GitHubImageStore:
    """Upload images to ``{repo}/images`` using the GitHub Contents API.

    Filenames are content-addressed (sha256 prefix), so repeated conversions of
    the same document reuse the same image instead of creating duplicates.
    """

    name = "github"

    def __init__(
        self,
        *,
        token: str,
        repo: str,
        branch: str = "main",
        cdn_base: str | None = None,
        timeout: float = 20.0,
        max_retries: int = 3,
        session: requests.Session | None = None,
    ) -> None:
        if not token:
            raise ImageStoreConfigError("GITHUB_TOKEN 未配置")
        if not repo or "/" not in repo or repo.count("/") != 1:
            raise ImageStoreConfigError("GITHUB_REPO 需要是 owner/repo 格式")
        self.token = token
        self.repo = repo.strip("/")
        self.branch = branch or "main"
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.session = session or requests.Session()
        owner, name = self.repo.split("/")
        self.cdn_base = (cdn_base or f"https://cdn.jsdelivr.net/gh/{owner}/{name}@{self.branch}/images").rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def store(self, data: bytes, filename: str, content_type: str = "application/octet-stream") -> str:
        if not data:
            raise ImageUploadError("图片内容为空")
        digest = hashlib.sha256(data).hexdigest()[:16]
        safe_name = f"{digest}_{_safe_filename(filename)}"
        url = f"https://api.github.com/repos/{self.repo}/contents/images/{quote(safe_name)}"
        cdn_url = f"{self.cdn_base}/{quote(safe_name)}"
        last_error: Exception | None = None

        for attempt in range(self.max_retries):
            try:
                existing = self.session.get(url, headers=self._headers(), timeout=self.timeout)
                if existing.status_code == 200:
                    return cdn_url
                if existing.status_code not in (404, 403):
                    raise ImageUploadError(f"GitHub API GET 返回 {existing.status_code}")
                if existing.status_code == 403:
                    # 403 can also mean the file does not exist yet for a fine-grained token;
                    # try creating it and let PUT report a real permission error if any.
                    pass

                payload = {
                    "message": f"Upload {safe_name} via word2md",
                    "content": base64.b64encode(data).decode("ascii"),
                    "branch": self.branch,
                }
                response = self.session.put(url, json=payload, headers=self._headers(), timeout=self.timeout)
                if response.status_code in (200, 201):
                    return cdn_url
                # A concurrent upload may have created the file between GET and PUT.
                if response.status_code in (409, 422):
                    check = self.session.get(url, headers=self._headers(), timeout=self.timeout)
                    if check.status_code == 200:
                        return cdn_url
                raise ImageUploadError(f"GitHub API PUT 返回 {response.status_code}: {response.text[:200]}")
            except (requests.RequestException, ImageUploadError) as exc:
                last_error = exc
                if isinstance(exc, ImageUploadError) and "403" in str(exc):
                    break
                if attempt + 1 < self.max_retries:
                    time.sleep(0.4 * (2**attempt))
                    continue
                break
        raise ImageUploadError(f"图片上传失败：{last_error}")


def build_image_store(
    mode: str | None = None, env: Mapping[str, str] | None = None
) -> ImageStore:
    """Resolve an image storage backend from an explicit mode or environment.

    ``mode`` / ``IMAGE_STORAGE`` accepts ``auto`` (default), ``github``,
    ``inline`` or ``placeholder``.  In ``auto`` mode GitHub is used when both
    ``GITHUB_TOKEN`` and ``GITHUB_REPO`` are configured, otherwise images are
    embedded as data URIs.
    """
    env = os.environ if env is None else env
    selected = (mode or env.get("IMAGE_STORAGE") or "auto").strip().lower()
    if selected == "inline":
        return InlineImageStore()
    if selected == "placeholder":
        return PlaceholderImageStore()
    token = (env.get("GITHUB_TOKEN") or "").strip()
    repo = (env.get("GITHUB_REPO") or "").strip()
    if selected == "github":
        return GitHubImageStore(
            token=token,
            repo=repo,
            branch=(env.get("GITHUB_BRANCH") or "main").strip() or "main",
            cdn_base=(env.get("GITHUB_CDN_BASE") or "").strip() or None,
            timeout=float(env.get("GITHUB_TIMEOUT", "20")),
        )
    if selected != "auto":
        raise ImageStoreConfigError("image_mode 只支持 auto、github、inline、placeholder")
    if token and repo:
        return GitHubImageStore(
            token=token,
            repo=repo,
            branch=(env.get("GITHUB_BRANCH") or "main").strip() or "main",
            cdn_base=(env.get("GITHUB_CDN_BASE") or "").strip() or None,
            timeout=float(env.get("GITHUB_TIMEOUT", "20")),
        )
    return InlineImageStore()
