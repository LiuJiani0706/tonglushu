# 同路书本地 JiuwenSwarm 接入

## 使用范围

原环境的 baseline 和 swarm 保持可选。新增 `TLS_PLANNER=jiuwenswarm`，只有生成请求选择 `mode=real` 才走平台。行前生成、行中单站变更、已有草稿的回复和发布仍使用原接口。前端可从 `GET /api/health` 读取 planner，从 runs 的 trace 查看平台、审核、只读工具、规划、问题登记及收件状态。页面本身由前端工作区维护。

本次验证为 macOS arm64 和 Python 3.12，使用本机 Ollama。平台运行服务嵌入 FastAPI。产品没有对外暴露平台管理端口、启用聊天渠道、托管个人工作空间或默认写入平台长期记忆。旧版环境不包含平台包，请用独立环境启动。

## 本地运行

在仓库根目录执行。锁文件仅覆盖本项目实测模块，包含 194 个按版本和散列固定的包。平台发行包还声明其他功能所需的依赖，不能把此安装当作全功能平台。已创建独立环境时直接使用该环境的 Python 跳过新建和安装。

```sh
python3.12 -m venv .venv-jiuwen
py=.venv-jiuwen/bin/python
"$py" -m pip install --require-hashes --only-binary=:all: --no-deps -r docs/jiuwenswarm/runtime-macos-arm64.lock
```

以下示例启用本地模型，使用单独的本地数据库，并且只在本机监听。Ollama 需要已加载或安装支持工具调用的指定模型。示例中 local-only 只是本机客户端的占位值。不要用该值调用外部服务。模型或配置缺失时真实任务失败，不会改用规则演示。

```sh
export PYTHON_DOTENV_DISABLED=1 TLS_PLANNER=jiuwenswarm TLS_STORE=sqlite
export TLS_DB="$PWD/data/platform-local.sqlite" JIUWENSWARM_DATA_DIR="$PWD/data/platform-profile"
export MODEL_PROVIDER=OpenAI MODEL_BASE_URL=http://127.0.0.1:11434/v1
export MODEL_NAME=qwen3:4b-instruct-2507-q4_K_M MODEL_API_KEY=local-only
export NO_PROXY=localhost,127.0.0.1
"$py" -B -m uvicorn backend.app:app --host 127.0.0.1 --port 8091
```

单进程使用 SQLite。已由平台发出的待确认草稿需要在含平台模块的环境回答。换回原环境前先处理这些草稿，或在原环境重新生成并复核。缺少平台时，原平台回复会返回 503，避免错误确认。

## 复验

在仓库根目录选定 `py`。脚本自动使用临时数据库和合成资料，不依赖用户订单。仅启动与测试有关的本地回环服务。不要以优化模式禁用断言。

```sh
export PYTHON_DOTENV_DISABLED=1 TLS_STORE=sqlite
export JIUWENSWARM_DATA_DIR="$PWD/data/platform-test"
"$py" -B -m pytest -q -p no:cacheprovider tests
"$py" -B scripts/check_platform.py
CHECK_DECISION=reject "$py" -B scripts/check_platform.py
"$py" -B scripts/check_swarm.py --platform
"$py" -B scripts/check_platform_http.py
mkdir -p dist
"$py" -B scripts/check_asset.py "$PWD/dist/window-planner-local.zip" --pack --live
```

打包脚本不覆盖已有文件。复测同一 ZIP 时去掉 `--pack`。本地导入之前逐文件确认归档与项目中的 21 份白名单源文件相符。平台测试调用官方 SkillManager 安装、列出、读取，再检查安装文件并运行随包脚本。可独立安装的版本见 [技能说明](../../ecosystem/window-planner/README.md)。

## 执行边界

- [运行适配](../../backend/platform_team.py) 在生命周期中启动 AgentRuntime 并注入应用的 Runner.start。RuntimeSessionCoordinator.run_team_stream 调度实际规划，执行时核对平台登记的任务。沿用 [同路书双 Agent](../../backend/swarm.py) 和 SwarmFlow，审核角色必须实际调用 inspect_schedule。平台未接管自研业务编排。
- 对草稿中的每位受影响成员生成独立问题。平台会话仅登记匿名关联号，确认登记后关闭本轮会话。SQLite 保存版本和问题。回复时先验证成员、草稿、时限，再由新的平台会话从当前待答集合恢复，核对撤下的恰为本题。失败时回滚。无需模型一直等待。平台原生聊天通道、完整平台内存会话迁移及跨机恢复未在本次实现。
- 重启时生成中的任务由原逻辑标为失败，不能从半截模型调用自动续算。已生成草稿的回答在重启后可继续。拒绝、超时或尚未确认均阻止发布。只允许组织者在独立操作中发布。
- 本机检查没有覆盖云端登录、网络传输渠道、多租户或长期记忆。完整发行包的 pip check 会列出未安装的模块，不能以此环境交付完整平台。使用独立环境以避免改变原项目锁定版本。
