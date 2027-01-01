"""Create allowlisted CloudBase source snapshots; never uploads by itself."""

import argparse
import json
import shutil
from pathlib import Path
from urllib.parse import urlparse

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--api-origin", help="Returned CloudRun HTTPS origin (no /api)")
args = parser.parse_args()
origin = (args.api_origin or "").rstrip("/")
if origin:
    parsed = urlparse(origin)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username
    ):
        parser.error("--api-origin must be an HTTPS origin")

out = root / ".cloudbase/deploy"
backend = out / "backend"
frontend = out / "frontend"
for folder in (backend, frontend):
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
shutil.copytree(
    root / "backend",
    backend / "backend",
    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
)
for name in ("requirements.txt", "requirements.lock"):
    shutil.copy2(root / name, backend / name)
shutil.copy2(root / "cloudbase/Dockerfile", backend / "Dockerfile")
(backend / ".dockerignore").write_text(
    ".env*\n.git\n__pycache__\n*.pyc\n", encoding="utf-8"
)
shutil.copytree(root / "web", frontend, dirs_exist_ok=True)
(frontend / "config.js").write_text(
    "// Public API origin only; no credentials.\nwindow.TLS_API_BASE = "
    + json.dumps(origin + "/api" if origin else "/api")
    + ";\nwindow.TLS_CLOUD = " + ("true" if origin else "false") + ";\n",
    encoding="utf-8",
)
files = [str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()]
assert not any(Path(p).name.startswith(".env") or p.endswith(".sqlite") for p in files)
print(
    f"Prepared {len(files)} files in {out}; no data, .env, node_modules, or virtual environment."
)
if not origin:
    print(
        "Frontend API origin is pending; re-run with --api-origin after backend deployment."
    )
