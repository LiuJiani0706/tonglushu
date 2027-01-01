---
name: window-planner
kind: swarm-skill
version: 0.1.0
description: 按证据检查一个时间安排，保护已锁定时段并在冲突时提出替代时间。适用于预约到场与多人会议。需要输入带时区的时间、截止依据、成员忙时与候选时间。不处理订票、整日排程或代签。
roles:
  - id: planner
    kind: ai_agent
    purpose: 核对用户首选时间并报告校验工具的判断
    skills: []
    tools: [check_window]
  - id: replanner
    kind: ai_agent
    purpose: 在硬约束满足时比较候选时段
    skills: []
    tools: []
  - id: reviewer
    kind: human_agent
    purpose: 查看变更并独立决定接受或拒绝
    skills: []
    tools: []
---

# 有证据的单项时间调整

## Workflow

按 README 启动随包宿主。先以原时间为首选，核查真实来源及锁定时段。发生冲突时最多尝试两轮改时，逐次复核。无解或缺证据时列出问题。确认后只返回结果。

## Roles

planner 负责原方案的工具核查，replanner 负责选时，reviewer 作出本次决定。宿主的规则校验独立于模型，任何角色均无业务写权限。

## Files

协作流程见 workflow.md，权限见 bind.md，工具见 dependencies.yaml。角色说明存放在 roles/。schemas/ 定义输入输出。scripts/run_local.py 注册宿主工具并执行 scripts/workflow.py。examples/ 提供两份合成输入。
