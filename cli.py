"""Any2MD command line interface: convert files locally or start the local web UI."""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import webbrowser
from pathlib import Path

from dispatcher import SUPPORTED_EXTENSIONS, SUPPORTED_FORMATS, convert_file
from image_store import build_image_store
from media_engine import is_asr_available, is_ffmpeg_available
from ocr_engine import is_ocr_available, is_pdf_available

VERSION = "0.4.0"


def _capabilities() -> dict[str, bool]:
    return {
        "docx": True,
        "pdf": is_pdf_available(),
        "ocr": is_ocr_available(),
        "asr": is_asr_available(),
        "ffmpeg": is_ffmpeg_available(),
    }


def _command_convert(args: argparse.Namespace) -> int:
    source = Path(args.input)
    if not source.is_file():
        print(f"文件不存在：{source}", file=sys.stderr)
        return 2
    options: dict[str, object] = {
        "frame_interval": args.frame_interval,
        "max_frames": args.max_frames,
        "media": {
            "whisper_model": args.whisper_model,
            "language": args.language,
        },
    }
    try:
        store = build_image_store(args.image_mode)
        result, kind = convert_file(
            source.read_bytes(),
            source.name,
            image_store=store,
            options=options,
        )
    except Exception as exc:
        print(f"转换失败：{exc}", file=sys.stderr)
        return 1

    if args.output == "-":
        sys.stdout.write(result.markdown)
    else:
        output = Path(args.output) if args.output else source.with_suffix(".md")
        output.write_text(result.markdown, encoding="utf-8")
        print(f"已生成 {output}（格式：{kind}，{result.stats.characters} 字符）")
    for warning in result.stats.warnings:
        print(f"提示：{warning}", file=sys.stderr)
    return 0


def _command_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except Exception as exc:
        print(f"缺少 uvicorn：{exc}", file=sys.stderr)
        return 1
    if args.open:
        def _open() -> None:
            time.sleep(1.2)
            webbrowser.open(f"http://{args.host}:{args.port}/")
        threading.Thread(target=_open, daemon=True).start()
    uvicorn.run("app:app", host=args.host, port=args.port, log_level="info")
    return 0


def _command_info(_: argparse.Namespace) -> int:
    print(
        json.dumps(
            {
                "name": "Any2MD",
                "version": VERSION,
                "formats": SUPPORTED_FORMATS,
                "extensions": sorted(SUPPORTED_EXTENSIONS),
                "capabilities": _capabilities(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="any2md", description="Any2MD：文档 / 图片 / 音视频 → Markdown")
    parser.add_argument("--version", action="version", version=f"Any2MD {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    convert = sub.add_parser("convert", help="转换单个本地文件为 Markdown")
    convert.add_argument("input", help="输入文件（docx/pdf/图片/音频/视频）")
    convert.add_argument("-o", "--output", default="", help="输出 .md 路径；默认与输入同名；'-' 输出到 stdout")
    convert.add_argument("--image-mode", choices=["auto", "github", "inline", "placeholder"], default=None)
    convert.add_argument("--frame-interval", type=float, default=5.0, help="视频抽帧间隔秒数")
    convert.add_argument("--max-frames", type=int, default=12, help="视频最多 OCR 帧数")
    convert.add_argument("--whisper-model", default="", help="faster-whisper 模型，默认读取 WHISPER_MODEL 或 small")
    convert.add_argument("--language", default="", help="语音语言，如 zh / en；默认自动检测")
    convert.set_defaults(func=_command_convert)

    serve = sub.add_parser("serve", help="启动本地网页界面（默认只监听 127.0.0.1）")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    serve.set_defaults(func=_command_serve)

    info = sub.add_parser("info", help="查看支持的格式与本地引擎可用性")
    info.set_defaults(func=_command_info)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
