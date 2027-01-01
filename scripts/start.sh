#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -x .venv/bin/python ]]; then
  echo '请先按 README 创建 Python 3.11–3.13 的 .venv 并安装 requirements.txt。'
  exit 1
fi
exec .venv/bin/python -m uvicorn backend.app:app --host "${TLS_HOST:-127.0.0.1}" --port "${PORT:-8808}" --workers 1
