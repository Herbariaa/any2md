#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/any2md ]; then
  echo "还没有安装，请先运行 ./install.sh" >&2
  exit 1
fi
exec .venv/bin/any2md serve --open "$@"
