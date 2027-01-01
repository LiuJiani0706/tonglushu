# 系统架构与责任边界

[线上体验版](../online/README.md)通过静态 H5 调用云托管 FastAPI。服务端使用硅基流动推理和识图，向 CloudBase PostgreSQL 按版本提交变更。云端关闭本机后台提醒。工作流、成员答复与发布校验沿用下图的核心逻辑。

同路书把正式行程与建议草稿分开保存。参与者可查看当前执行版本，组织者负责发布。规划智能体和审核智能体均无发布权限。下图以[本机验收版](../README.md)为准，说明浏览器选择真实模型、服务配置为 JiuwenSwarm 时的调用路径。

```mermaid
flowchart TB
    H["组织者与同行人 · H5"] -->|提交资料、偏好、调整要求| API["FastAPI · 身份、角色、版本校验"]
    API -->|可选截图| OCR["Apple Vision · 本地解析"]
    OCR -->|候选字段交用户核实| H
    API -->|已确认资料| DB[("SQLite · 旅行、草稿、正式版、历史")]
    API -->|真实模型任务| W["openJiuwen Workflow"]
    W --> R["JiuwenSwarm AgentRuntime 与团队会话"]
    R --> S{"同路书 SwarmFlow"}
    S -->|城市推荐或动态调整| P["规划员提出候选地点或修改意图"]
    P --> B["限定范围、安排时间、匹配路网"]
    B --> A["审核员调用 inspect_schedule"]
    S -->|整理已有地点| A2["审核员先核对现状"]
    A2 --> P2["规划员生成结构化方案"]
    A --> C["服务端复核预约、目标、时序与成员约束"]
    P2 --> C
    C -->|生成草稿与待答问题| DB
    DB -->|成员按自己的身份读取| H
    H -->|本人回答及组织者发布| V["校验草稿、权限、有效期和风险确认"]
    V -->|保存新版本| DB
    DB -->|当前有效版本| D["浏览器下载 Markdown 路书"]
```

## 模块对应关系

即使阅读器不支持流程图，也可根据下表在源码仓库中追踪一次操作。

| 层次 | 工作内容 | 实现位置 |
|---|---|---|
| 浏览器 | 建团和邀请，输入资料，查看分歧，调整和导出。通过同源 /api 调用后端。 | `web/app.js`、`web/collaboration.js`、`web/setup-state.js` |
| 服务与存储 | 校验成员、操作权限和版本，维护任务及旅行快照。 | `backend/app.py`、`store.py`、`domain.py` |
| 资料与路网 | 识图、候选字段核对、城市筛选、相邻站路程与顺序。 | `backend/vision.swift`、`receipts.py`、`city_catalog.py`、`routing.py` |
| 工作流与会话 | 管理一次整理的输入、阶段、团队会话、模型工具及输出。 | `backend/workflow.py`、`platform_team.py`、`swarm.py` |
| 场景编排 | 城市推荐、已有行程、动态调整分别使用不同顺序的流程。 | `backend/discovery_flow.py`、`trip_flow.py`、`dynamic_flow.py` |
| 可修改范围 | 核对单站、已核实改约、同日顺延和指定时刻。 | `backend/proposals.py`、`booking_changes.py`、`dynamic.py`、`request_times.py` |
| 人工决定 | 处理成员偏好、本人答复、风险确认和正式版发布。 | `backend/coordination.py`、`decisions.py`、`app.py` |

## 数据流和异常处理

模型运行在本机 Ollama，浏览器无须持有模型密钥。启动脚本禁用外部地点查询，仅加载随仓库提供的六城快照。截图识别结果须先核实。演示用独立临时库和虚构数据，浏览器身份只适用于当前局域演示场景，服务仅绑定本机。

误选目标、旧草稿、模型运行失败或成员未完成必要确认时，不得覆盖当前正式版。已经确认原预约变更时，旧记录保留并标注失效，旧版导出暂停。只有组织者明确接受相关风险并发布后，同行人才能下载含新预约的正式版。
