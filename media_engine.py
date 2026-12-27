"""Audio transcription and video (speech + frame OCR) → Markdown.

Heavy dependencies are optional and lazy-loaded:
- ``faster-whisper`` for speech-to-text (CPU ``int8`` by default, or CUDA);
- system ``ffmpeg`` / ``ffprobe`` for decoding and frame extraction;
- RapidOCR (see ``ocr_engine``) for text in sampled video frames.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

import numpy as np

from converter import ConversionError, ConversionStats
from ocr_engine import ocr_image_bytes


class MediaUnavailableError(RuntimeError):
    """Raised when ffmpeg / faster-whisper is not available."""


_whisper_models: dict[tuple[str, str, str], Any] = {}


def is_ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def is_asr_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except Exception:
        return False
    return True


def _get_whisper_model(options: dict[str, Any] | None = None) -> tuple[Any, str]:
    options = options or {}
    model_size = str(options.get("whisper_model") or os.getenv("WHISPER_MODEL") or "small")
    device = str(options.get("whisper_device") or os.getenv("WHISPER_DEVICE") or "cpu")
    default_compute = "int8" if device == "cpu" else "float16"
    compute_type = str(
        options.get("whisper_compute_type")
        or os.getenv("WHISPER_COMPUTE_TYPE")
        or default_compute
    )
    key = (model_size, device, compute_type)
    if key not in _whisper_models:
        try:
            from faster_whisper import WhisperModel
        except Exception as exc:
            raise MediaUnavailableError(
                "语音转写引擎不可用：请安装 faster-whisper（pip install -e '.[media]'）"
            ) from exc
        _whisper_models[key] = WhisperModel(model_size, device=device, compute_type=compute_type)
    return _whisper_models[key], model_size


def format_timestamp(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def transcribe_file(path: str | Path, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Transcribe an audio/video file with faster-whisper."""
    model, model_name = _get_whisper_model(options)
    options = options or {}
    language = str(options.get("language") or "").strip() or None
    audio_input: Any = str(path)
    if shutil.which("ffmpeg"):
        try:
            # Decode with ffmpeg instead of relying on PyAV's decoder (av >= 16
            # removed a keyword faster-whisper still passes).
            raw = _run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(path),
                    "-f",
                    "f32le",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-",
                ],
                timeout=180,
            ).stdout
            if raw:
                audio_input = np.frombuffer(raw, dtype=np.float32)
        except Exception:
            audio_input = str(path)
    try:
        segments_iter, info = model.transcribe(
            audio_input,
            language=language,
            beam_size=5,
            vad_filter=True,
        )
        segments: list[dict[str, Any]] = []
        parts: list[str] = []
        for segment in segments_iter:
            text = (segment.text or "").strip()
            if not text:
                continue
            segments.append(
                {"start": float(segment.start), "end": float(segment.end), "text": text}
            )
            parts.append(text)
    except Exception as exc:
        raise ConversionError(f"语音转写失败：{exc}") from exc
    return {
        "text": "\n".join(parts),
        "segments": segments,
        "duration": float(getattr(info, "duration", 0.0) or 0.0),
        "language": str(getattr(info, "language", "") or language or ""),
        "model": model_name,
    }


def _audio_markdown(stem: str, transcript: dict[str, Any]) -> str:
    text = transcript["text"].strip()
    language = transcript.get("language") or "未知"
    duration = format_timestamp(transcript.get("duration", 0.0))
    lines = [
        f"# 语音转写：{stem}",
        "",
        f"> 引擎：faster-whisper（{transcript.get('model', '')}） · 语言：{language} · 时长：{duration}",
        "",
        "## 全文",
        "",
        text or "未识别到语音内容。",
    ]
    segments = transcript.get("segments") or []
    if segments:
        lines += ["", "## 带时间戳的片段", ""]
        for segment in segments:
            start = format_timestamp(segment["start"])
            end = format_timestamp(segment["end"])
            lines.append(f"- [{start}–{end}] {segment['text']}")
    return "\n".join(lines).strip() + "\n"


def convert_audio_to_markdown(
    data: bytes,
    filename: str,
    *,
    options: dict[str, Any] | None = None,
    transcribe_fn: Callable[[str | Path, dict[str, Any] | None], dict[str, Any]] | None = None,
) -> tuple[str, ConversionStats]:
    stem = Path(filename).stem or "audio"
    suffix = Path(filename).suffix or ".wav"
    with tempfile.TemporaryDirectory(prefix="any2md-audio-") as tmp:
        audio_path = Path(tmp) / f"input{suffix}"
        audio_path.write_bytes(data)
        transcript = (transcribe_fn or transcribe_file)(audio_path, options or {})
    markdown = _audio_markdown(stem, transcript)
    stats = ConversionStats(
        headings=3 if transcript.get("segments") else 2,
        paragraphs=1,
        characters=len(markdown),
        duration_s=float(transcript.get("duration", 0.0)),
        engine=f"faster-whisper（{transcript.get('model', '')}）",
    )
    if not transcript.get("text", "").strip():
        stats.warnings.append("未识别到语音内容")
    return markdown, stats


def _run(cmd: list[str], timeout: float = 120.0) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise MediaUnavailableError("需要系统安装 ffmpeg / ffprobe") from exc
    except subprocess.TimeoutExpired as exc:
        raise ConversionError("音视频处理超时") from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or b"").decode("utf-8", errors="replace").strip()
        raise ConversionError(f"ffmpeg 处理失败：{stderr[-300:]}") from exc


def _probe_duration(path: str | Path) -> float:
    result = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ],
        timeout=30,
    )
    try:
        return float(result.stdout.decode("utf-8", errors="replace").strip())
    except ValueError:
        return 0.0


def _extract_frames(
    video_path: str | Path,
    duration: float,
    interval: float,
    max_frames: int,
    workdir: Path,
) -> list[tuple[float, bytes]]:
    timestamps: list[float] = []
    if duration <= 0:
        timestamps = [0.0]
    else:
        t = 0.0
        while t < duration and len(timestamps) < max_frames:
            timestamps.append(t)
            t += interval
    frames: list[tuple[float, bytes]] = []
    for index, timestamp in enumerate(timestamps):
        frame_path = workdir / f"frame_{index:03d}.jpg"
        _run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{timestamp:.3f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-vf",
                "scale='min(1280,iw)':-2",
                "-q:v",
                "3",
                str(frame_path),
            ],
            timeout=60,
        )
        if frame_path.exists():
            frames.append((timestamp, frame_path.read_bytes()))
    return frames


def _extract_audio(video_path: str | Path, workdir: Path) -> Path:
    audio_path = workdir / "audio.wav"
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            str(audio_path),
        ],
        timeout=180,
    )
    return audio_path


def convert_video_to_markdown(
    data: bytes,
    filename: str,
    *,
    options: dict[str, Any] | None = None,
    frame_interval: float = 5.0,
    max_frames: int = 12,
    ocr_fn: Callable[[bytes], str] | None = None,
    transcribe_fn: Callable[[str | Path, dict[str, Any] | None], dict[str, Any]] | None = None,
) -> tuple[str, ConversionStats]:
    if not is_ffmpeg_available():
        raise MediaUnavailableError("视频处理需要系统安装 ffmpeg 与 ffprobe")
    options = options or {}
    interval = max(1.0, float(frame_interval or 5.0))
    frame_limit = max(1, min(int(max_frames or 12), 60))
    stem = Path(filename).stem or "video"
    suffix = Path(filename).suffix or ".mp4"
    warnings: list[str] = []
    transcript: dict[str, Any] | None = None
    frame_texts: list[tuple[float, str]] = []
    duration = 0.0

    with tempfile.TemporaryDirectory(prefix="any2md-video-") as tmp:
        workdir = Path(tmp)
        video_path = workdir / f"input{suffix}"
        video_path.write_bytes(data)
        try:
            duration = _probe_duration(video_path)
        except Exception as exc:
            warnings.append(f"无法读取视频时长：{exc}")

        # Speech track
        try:
            audio_path = _extract_audio(video_path, workdir)
            transcript = (transcribe_fn or transcribe_file)(audio_path, options)
            if not duration:
                duration = float(transcript.get("duration", 0.0))
        except MediaUnavailableError as exc:
            warnings.append(f"语音转写不可用：{exc}")
        except Exception as exc:
            warnings.append(f"语音转写失败：{exc}")

        # Sampled frames + OCR
        ocr = ocr_fn or ocr_image_bytes
        try:
            frames = _extract_frames(video_path, duration, interval, frame_limit, workdir)
        except Exception as exc:
            frames = []
            warnings.append(f"视频抽帧失败：{exc}")
        for timestamp, frame_bytes in frames:
            try:
                text = ocr(frame_bytes).strip()
            except Exception as exc:
                text = ""
                warnings.append(f"{format_timestamp(timestamp)} 帧 OCR 失败：{exc}")
            if text:
                frame_texts.append((timestamp, text))

    if transcript is None and not frame_texts:
        if not is_asr_available() and not is_ffmpeg_available():
            raise MediaUnavailableError("视频转写需要 faster-whisper 与 ffmpeg")
        warnings.append("未能从视频中提取到语音或画面文字")

    lines = [
        f"# 视频转写：{stem}",
        "",
        (
            f"> 时长：{format_timestamp(duration)} · 语音："
            f"{('faster-whisper（' + str(transcript.get('model', '')) + '）') if transcript else '不可用'}"
            f" · 画面 OCR：每 {interval:g} 秒最多 {frame_limit} 帧"
        ),
        "",
        "## 语音转写",
        "",
    ]
    if transcript and transcript.get("text", "").strip():
        lines.append(transcript["text"].strip())
        segments = transcript.get("segments") or []
        if segments:
            lines += ["", "### 带时间戳的片段", ""]
            for segment in segments:
                lines.append(
                    f"- [{format_timestamp(segment['start'])}–{format_timestamp(segment['end'])}] {segment['text']}"
                )
    else:
        lines.append("未识别到语音内容。")
    lines += ["", "## 画面文字（采样帧 OCR）", ""]
    if frame_texts:
        for timestamp, text in frame_texts:
            lines += [f"### {format_timestamp(timestamp)}（采样时间）", "", text, ""]
    else:
        lines.append("未识别到画面文字。")

    markdown = "\n".join(lines).strip() + "\n"
    engines: list[str] = []
    if transcript:
        engines.append(f"faster-whisper（{transcript.get('model', '')}）")
    if frame_texts:
        engines.append("RapidOCR")
    stats = ConversionStats(
        headings=2 + (1 if transcript and transcript.get("segments") else 0) + len(frame_texts),
        paragraphs=(1 if transcript and transcript.get("text", "").strip() else 0) + len(frame_texts),
        characters=len(markdown),
        duration_s=duration,
        frames=len(frame_texts),
        warnings=warnings,
        engine=" + ".join(engines) or "ffmpeg",
    )
    return markdown, stats
