"""Validate and package the zero-bundler web client; no global install required."""

from pathlib import Path
import compileall, os, shutil, subprocess

root = Path(__file__).resolve().parents[1]
assert compileall.compile_dir(root / "backend", quiet=1)
node = os.getenv("NODE_BIN") or shutil.which("node")
if not node:
    raise SystemExit("需要 Node.js 20+；或设置 NODE_BIN 指向 Node 可执行文件")
for module in (root / "web").rglob("*.js"):
    subprocess.run([node, "--check", str(module)], check=True)
out = root / "dist"
out.mkdir(exist_ok=True)
shutil.copytree(root / "web", out, dirs_exist_ok=True)
print("Build passed: Python compilation, JavaScript syntax, web assets → dist/")
