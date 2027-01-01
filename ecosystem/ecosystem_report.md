# openJiuwen 生态使用与贡献说明

故宫改约之后，下午的景山和北海可以顺延，已经订好的晚餐要保留。把这个问题换成“讲者晚到，后面的会议怎么排”，需要核对的事情很相似。我把同路书里处理时间、预约和个人答复的规则整理成七项可独立试用的工具和技能。

[源码与使用示例](https://github.com/LiuJiani0706/tonglushu/tree/main/ecosystem)随项目提供。以下路径从仓库根目录算起。

## 1. 框架实际承担的工作

| 能力与版本 | 接入位置 | 本次承担的任务 |
|---|---|---|
| [openJiuwen agent-core](https://github.com/openJiuwen-ai/agent-core)，openjiuwen 0.1.22 | `backend/workflow.py`、`backend/swarm.py` | Workflow 组织阶段，ReActAgent 负责规划或审核，结构化输出约束候选和意图。审核员调用只读工具 `inspect_schedule`。 |
| [JiuwenSwarm](https://github.com/openJiuwen-ai/jiuwenswarm)，workswarm 0.2.10 | `backend/platform_team.py` | AgentRuntime 和 RuntimeSessionCoordinator 管理团队任务、会话与成员问题。执行轨迹记录实际成功或失败状态。 |
| SwarmFlow | `backend/trip_flow.py`、`discovery_flow.py`、`dynamic_flow.py` | 团队定义流程顺序。整理已有行程先审核后规划。新地点推荐及动态调整先规划，再审核实际排程。 |
| 本地模型与业务层 | `backend/proposals.py`、`dynamic.py`、`decisions.py` | Qwen3 4B 解析意图。团队实现预约保护、成员独立答复、核对路线和正式版发布。模型没有代客改签和发布权限。 |

视频里，组织者核实新预约后，JiuwenSwarm 协调规划员和审核员，工具核对新的行程。审核页展示两段步行时间。因为还不知道具体餐厅，最后一段保留待核提示。详见[本轮执行记录与导出样例](../docs/verification.md)。

## 2. 团队提取的可复用资产

| 类型 | 源码目录 | 适用场景与可验证结果 |
|---|---|---|
| Plugin | `ecosystem/plugins/tls-revision-guard` | 保护已有预约，预演同日顺延。可用于参访、会议和看展。33 例。 |
| Plugin | `ecosystem/plugins/tls-time-audit` | 从截止时间与缓冲时间反推最晚到场，检查转场余量。22 例。 |
| Plugin | `ecosystem/plugins/tls-chinese-timeline` | 核对中文日期、序数、保留或变更要求。34 例。 |
| Plugin | `ecosystem/plugins/tls-route-order` | 使用调用方提供的有向路程表比较路线，保留指定首末站。17 例。 |
| Plugin | `ecosystem/plugins/tls-member-decisions` | 核对多人独立答复、版本和重复回复，保留不同意及未回复。22 例。 |
| Skill | `ecosystem/skills/tls-group-preferences` | 把多人预算换算到同一口径，区分每位参与者的时间和偏好分歧。17 例。 |
| Swarm Skill | `ecosystem/window-planner` | 针对一个会议或预约核对时间并提出备选方案，等待人工选择。仅输出建议与决定，不执行发布。 |

前五项共七个工具，合计 128 个合成用例。独立 Skill 另有 17 个用例。这六项还共同运行了一个会议前午茶的样例。独立 Swarm Skill 另行验证，12 个场景中有 10 次真实模型流程，另 2 个因证据不足在推理前停止。测试使用脚本提供可重复选择，不能算作真人反馈。各资产来自项目业务方法的独立封装，产品运行时直接使用业务模块，不依赖从 Hub 在线安装这些候选包。

## 3. 复现一次跨资产协作

先按[部署说明](../docs/deployment.md)准备项目虚拟环境，再从仓库根目录执行。

```sh
.venv/bin/python -B ecosystem/verification/demo.py
.venv/bin/python -B ecosystem/plugins/tls-revision-guard/check.py
.venv/bin/python -I -S ecosystem/skills/tls-group-preferences/scripts/checks.py
tmp="$(mktemp -d)"
.venv/bin/python -B scripts/check_asset.py "$tmp/window-planner-0.1.0.zip" --pack --live
```

第一个命令采用虚构的午茶与展馆预约。用户只推迟午茶，预约保护核对通过，但计算出预计 16:00 到场，晚于安全到场时间 15:50。偏好技能发现一位成员最早 14:45 才能出发，结果保留其尚未答复的状态。各插件说明、manifest、输入结构与调用示例随各自目录提供。最后一条命令需要本机模型，先导入技能并逐文件比对，再验证真实模型流程。

## 4. 贡献边界

2027 年 1 月 1 日，臻于至善队·同路书已向 Agentic Hub 提交 5 个 Plugin、1 个 Skill 和 1 个 Swarm Skill，并完成飞书登记。提交当日七项回执均显示审核中，后续上架情况以平台为准。独立投稿包中的原创代码及配套说明采用 MIT 许可，许可范围不扩展到整个仓库。

业务工作流、规则、交互和独立封装由同路书实现。上游框架沿用原版，依赖与地图数据的来源见仓库 THIRD_PARTY.md。
