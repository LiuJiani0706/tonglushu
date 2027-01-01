# 依赖、数据和许可范围

本项目仅打包应用源码、静态素材、已选资料快照和复现文件。模型权重、Python 与 Node 依赖、系统 SDK、个人资料和运行库均不随源码分发。框架、数据和依赖的许可各自适用。

## 主要依赖

| 项目 | 使用范围 | 来源及许可说明 |
|---|---|---|
| openJiuwen agent-core | 工作流、智能体和工具。实装 openjiuwen 0.1.22。 | [核对源码与 Apache-2.0 许可](https://github.com/openJiuwen-ai/agent-core/blob/82ff036c69f0d583bac8e8394917e029f80df93d/LICENSE) |
| JiuwenSwarm | 团队运行时与 SwarmFlow。实装 workswarm 0.2.10。 | [核对源码与 Apache-2.0 许可](https://github.com/openJiuwen-ai/jiuwenswarm/blob/dc4e917511f7616df1335b7fbf6fa25360e84b94/LICENSE) |
| FastAPI、Uvicorn、HTTPX | 服务与调用 | [FastAPI](https://github.com/fastapi/fastapi) MIT、[Uvicorn](https://github.com/encode/uvicorn) BSD-3-Clause、[HTTPX](https://github.com/encode/httpx) BSD-3-Clause |
| Ollama、Qwen3 | 本地模型与推理 | [Ollama](https://github.com/ollama/ollama) MIT，模型取自 [Qwen3 4B Instruct 2507](https://ollama.com/library/qwen3:4b-instruct-2507-q4_K_M)，本机许可信息标为 Apache-2.0。 |
| Apple Vision、Swift 工具链 | 本地图片识别 | macOS 系统能力，遵循对应 Apple SDK 条款 |
| Playwright、pytest | 浏览器和单元测试 | [Playwright](https://github.com/microsoft/playwright) Apache-2.0、[pytest](https://github.com/pytest-dev/pytest) MIT |

两项上游源码链接用于说明审计时核对的版本。运行依赖以 `docs/jiuwenswarm/full-macos-arm64.lock` 内的发行文件哈希为准。未对上游源码打补丁。历史基础模式的顶层依赖与完整平台锁不同。Node 测试依赖见 `package-lock.json`。本表列明主要来源，未对所有间接依赖作法律审查。

## 资料和地图

- `backend/catalog/route_points.json` 与 `route_atlas.json` 使用 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) 数据，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。查询服务包括 Overpass 与 [OSRM / FOSSGIS](https://routing.openstreetmap.de/about.html)。[纠正地图](https://www.openstreetmap.org/fixthemap)。处理方式和数据范围见[路线说明](docs/ROUTE_OPTIMIZATION.md)。
- 六城资料来源随 `backend/catalog/cities.json` 各条记录提供。部分依据仅为检索摘要，时间、票价、开放和预约要求须再次核实。网页视觉素材沿用同路书原项目，未另外附加对外授权。
- 团队授权公开本次冻结快照供赛事查阅。项目原创代码和视觉素材未指定统一开源许可。生态候选保留封装时的 LICENSE.md 和内部版本说明。本次展示不代表向第三方另行授予再分发许可，地图数据和第三方组件各自的授权保持不变。
