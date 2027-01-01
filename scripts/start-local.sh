#!/usr/bin/env bash
# Start a single isolated session on this Mac. Use synthetic data only.
set -euo pipefail
umask 077
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/.."
py="${TLS_PYTHON:-$PWD/.venv/bin/python}"
port="${1:-19864}"
if [[ ! "$port" =~ ^[1-9][0-9]{3,4}$ ]] || ((port < 1024 || port > 65535)); then
  echo '请指定 1024 到 65535 之间的本机端口。' >&2
  exit 2
fi
if [[ ! -x "$py" || ! -x "$(dirname "$py")/tls-vision" ]]; then
  echo '未找到完整环境或本机识图程序，请按 README.md 安装依赖并编译识图程序。' >&2
  exit 1
fi
export PYTHON_DOTENV_DISABLED=1 TLS_STORE=sqlite TLS_PLANNER=jiuwenswarm
export TLS_API_ONLY=0 TLS_OCR=apple TLS_PUBLIC_LOOKUP=0
export JIUWENSWARM_CONFIG_URL=off OTEL_ENABLED=false NO_PROXY=127.0.0.1,localhost
export MODEL_PROVIDER=OpenAI MODEL_NAME=qwen3:4b-instruct-2507-q4_K_M
# Local Ollama's compatibility endpoint needs no credentials.
export MODEL_BASE_URL=http://127.0.0.1:11434/v1 MODEL_API_KEY=local-ollama
"$py" -B - <<'PY'
import os, json, urllib.request
try:
    with urllib.request.urlopen(os.environ["MODEL_BASE_URL"]+"/models",timeout=8) as r:
        models = [m["id"] for m in json.load(r)["data"]]
except (OSError, ValueError, KeyError):
    raise SystemExit("未连上本机模型服务。请先打开 Ollama。") from None
if os.environ["MODEL_NAME"] not in models:
    raise SystemExit("本机没有找到联调用的 Qwen 模型。")
PY
work="$(mktemp -d "${TMPDIR:-/tmp}/tonglushu-ui.XXXXXXXX")"
export TLS_DB="$work/trips.sqlite" JIUWENSWARM_DATA_DIR="$work/platform"
echo "服务就绪后请打开 http://127.0.0.1:${port}，只用虚构资料。按 Control+C 停止。"
echo '每次启动都使用新的临时库。'
exec "$py" -B -m uvicorn backend.app:app --no-access-log --host 127.0.0.1 --port "$port"
