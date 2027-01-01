# JiuwenSwarm 完整依赖环境

同路书使用本机 FastAPI 和平台运行服务。要看独立的官方个人版网关，请运行本文的网关检查。两个入口分别验证，默认启动方式保持原样。上次的 [194 包方案](README.md) 只适用于当时的功能子集，完整安装请使用本页。

## 本机已有环境

在同路书代码仓库根目录执行。以下路径对应本机两个相邻项目目录，其他机器按下一节新建。

```sh
py="$PWD/../../同路书/.platform/complete/bin/python"
"$py" -m pip check
```

## 其他机器重新创建

适用本轮实测的 Apple 芯片 Mac、macOS 14 及以上平台标签、CPython 3.12。实测 Python 3.12.14、pip 25.0.1。换系统或架构需重新解析与测试，切勿取消散列校验。这份[锁文件](full-macos-arm64.lock)包含 266 项，另有虚拟环境自带的 pip。仓库并不捆绑发行包或模型。

```sh
set -e
venv="$HOME/.venvs/tonglushu-jiuwen-full"
python3.12 -m venv "$venv"
py="$venv/bin/python"
lock=docs/jiuwenswarm/full-macos-arm64.lock
bootstrap="$(mktemp)"
grep -E '^(packaging|setuptools)==' "$lock" > "$bootstrap"
"$py" -m pip install --require-hashes -r "$bootstrap"
"$py" -m pip install --require-hashes --no-build-isolation -r "$lock"
"$py" -m pip check
"$venv/bin/uv" pip check --python "$py"
```

本轮先取得发行文件，在两套独立环境里使用本地文件源和上述约束安装。265 项用 wheel，jieba 0.42.1 只有源码归档，先安装锁定的构建工具再就地构建。散列覆盖下载的源码包。依赖解析保持开启。下载时若已有同一批文件，可在两次安装命令中加上 `--no-index --find-links /本地归档目录`。离线文件需包括 setuptools 和 packaging。

## 运行同路书

使用已安装的本机 Ollama 和 `qwen3:4b-instruct-2507-q4_K_M`。下面的值仅限本机环回接口。请勿在公开服务使用占位值。测试数据目录通过 mktemp 单独创建，重新启动时保留同一个 `profile` 值就能使用同一份数据。

```sh
profile="$(mktemp -d)"
export PYTHON_DOTENV_DISABLED=1 TLS_PLANNER=jiuwenswarm TLS_STORE=sqlite
export JIUWENSWARM_CONFIG_URL=off JIUWENSWARM_DATA_DIR="$profile/platform"
export TLS_DB="$profile/demo.sqlite"
export MODEL_PROVIDER=OpenAI MODEL_BASE_URL=http://127.0.0.1:11434/v1
export MODEL_NAME=qwen3:4b-instruct-2507-q4_K_M MODEL_API_KEY=local-only
export NO_PROXY=localhost,127.0.0.1
"$py" -B -m uvicorn backend.app:app --host 127.0.0.1 --port 8091
```

选择真实生成 `mode=real`。原有接口、权限和人工确认规则不变。不要将未确认的平台草稿交由缺少平台包的环境处理。

## 复测

另开终端，先在仓库根目录按上文选择 `py`。所有行程和身份为合成数据，涉及回复的测试由脚本驱动。网关检查会创建临时工作区和仅监听本机的独立模型进程。它读取本机 Ollama 默认模型库中的指定清单并引用现有模型文件，不拉取模型。内存不足时应结束其他占用模型的任务。

```sh
set -e
run="$(mktemp -d)"
export PYTHON_DOTENV_DISABLED=1 JIUWENSWARM_CONFIG_URL=off TLS_STORE=sqlite
export JIUWENSWARM_DATA_DIR="$run/platform"
"$py" -B -m pytest -q -p no:cacheprovider tests
"$py" -B scripts/check_platform.py
CHECK_DECISION=reject "$py" -B scripts/check_platform.py
"$py" -B scripts/check_swarm.py --platform
"$py" -B scripts/check_platform_http.py
"$py" -B scripts/check_jiuwen_memory.py
archive="$run/window-planner-0.1.0.zip"
"$py" -B scripts/check_asset.py "$archive" --pack --live
for arrival in 14:20 15:40 16:30; do
  "$py" -B scripts/check_jiuwen_gateway.py "$archive" --arrival "$arrival"
done
```

- [记忆检查](../../scripts/check_jiuwen_memory.py)通过 JiuwenMemory 的本地开发身份、普通用户权限和 SQLite 完成写入、换进程读取和跨用户拒绝。默认离线嵌入器采用哈希方式，不据此判断语义检索效果。产品未开启跨行程自动记忆。
- [网关检查](../../scripts/check_jiuwen_gateway.py)只接受本轮审核的 0.1.0 包。先用官方初始化流程准备临时目录，再等 AgentServer 的实际工作进程就绪，最后启动 Gateway。检查个人版 WebSocket 回执、会话、技能导入前后状态、模型流式回答、调用计量和关闭状态。该版本用启动日志判断何时可以连接，并用协议再确认。升级发行包时要复核这两个条件。
- 个人版系统提示和工具清单很长。实测默认模型服务的 4096 词元窗口会拒绝一次 19227 词元的请求。网关检查设置独立 32768 词元窗口。每次启动及生成可能超过一分钟。脚本确认真实模型给出的时间，回答不符会直接失败。
- [技能检查](../../scripts/check_asset.py)用官方管理器导入，逐文件对比、校验，并从安装位置运行 12 个用例。网关的普通对话和技能执行分开验收。没有启用外部聊天账号，也没有上传至社区。
