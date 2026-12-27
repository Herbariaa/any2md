#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "未找到 python3，请先安装 Python 3.10–3.12。" >&2
  exit 1
fi
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "提示：未检测到 ffmpeg。DOCX / PDF / 图片不受影响；音频与视频转写需要先安装 ffmpeg。"
fi

"$PYTHON" -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[media]"

echo
echo "Any2MD 已安装到 $(pwd)/.venv"
echo "启动网页界面：./run.sh"
echo "命令行转换：  .venv/bin/any2md convert <文件> -o <输出.md>"
echo "查看引擎：    .venv/bin/any2md info"
