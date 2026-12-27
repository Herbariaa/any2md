#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="$(python3 - <<'PY'
import re
from pathlib import Path
print(re.search(r'version = "([^"]+)"', Path('pyproject.toml').read_text(encoding='utf-8')).group(1))
PY
)"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

cp app.py cli.py converter.py dispatcher.py image_store.py media_engine.py ocr_engine.py \
   pyproject.toml requirements.txt requirements-media.txt requirements-dev.txt README.md LICENSE LOCAL_INSTALL.md "$STAGE/"
cp -R static "$STAGE/static"
cp local/install.sh local/run.sh local/install.ps1 local/run.ps1 "$STAGE/"
chmod +x "$STAGE/install.sh" "$STAGE/run.sh"

mkdir -p dist
OUT="dist/any2md-local-${VERSION}.zip"
rm -f "$OUT"
(cd "$STAGE" && zip -qr "$OLDPWD/$OUT" .)
echo "built $OUT ($(du -h "$OUT" | cut -f1))"
