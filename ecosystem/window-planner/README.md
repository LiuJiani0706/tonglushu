# 单项时间核查与重排 · 0.1.0

面向有固定预约或多人忙时的单一事件。调用方给出首选时刻、候选时间、目标与可核对的截止依据。此包仅输出提案、证据、未决问题和一次决定，所有结果均含 `published=false`。本地技术预览，未发布到 Hub。

## 从干净环境运行

解压后进入本目录。实测环境为 macOS arm64、Python 3.12，借助 Ollama 在本机 127.0.0.1 的 11434 端口运行 qwen3:4b-instruct-2507-q4_K_M。模型需预先就绪，依赖和模型均未随包分发。示例只含合成数据。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip check
.venv/bin/python -B scripts/checks.py
.venv/bin/python -B scripts/run_local.py examples/travel.json
.venv/bin/python -B scripts/run_local.py examples/meeting.json
.venv/bin/python -B -u scripts/checks.py --live
```

前两次示例运行会等待终端输入 accept 或 reject。默认 180 秒后返回 expired，读到空输入返回 pending。标准输出为 JSON，标准错误输出记录执行阶段和待确认的时间。测试专用选项 `--test-reply` 会在轨迹标记 scripted，只能用于合成检查。检查脚本额外验证真人等待超时、重复回复和工具故障。请在可信的本机终端使用，勿将原始业务资料、身份或订单写入输入或日志。

## 接入

按官方 SwarmSkill 结构在本机技能库导入完整 ZIP。按上述命令执行安装目录中的 run_local.py。该宿主通过 openJiuwen 的 AgentBackend 为 SwarmFlow 绑定两个独立 ReActAgent 和人工输入，注册唯一允许的 check_window。工作流依赖同目录的 window_rules.py 及 entry_window.py。如自建宿主，需让 scripts 目录可导入，为 planner 提供相同只读工具，并实现用户身份、单次回答及有效期。图形界面自动调度、远程 Hub 安装与跨进程恢复不在随包能力中。

## 数据约定

- 输入契约见 schemas/input.json。时间精确到分钟，包含 Z 或 UTC 偏移。区间含起点、不含终点。截止针对到达时刻，按截止证据所带偏移核对预约日。持续时长只用于与其他时段判断重叠。使用固定偏移，跨夏令时变化请由上游拆分。
- 参与者忙时、锁定事件、错日、截止和缓冲是硬约束。目标本身已锁定时须精确匹配起止。prefer_after 是软偏好。原方案通过硬约束就保留，重排优先减少软冲突，再按 goal 选择最早或最晚。最多重选两次。
- 工具接收当前运行中编号为 0 的首选项，读取宿主绑定的输入，返回 verdict、hard_count 和 unknown_count。无有效证据、多个截止相互矛盾或工具故障时停止并提示核实。工具不联网。未提供的约束不作推断。
- 输出见 schemas/output.json。checks 包含每次复核的硬冲突、偏好、未核实项、来源代号、原余量和安全余量。changes 始终表示建议差异。只有 approved 代表本次明确接受。rejected、expired、pending 均未获同意。unknown、infeasible、invalid_choice 分别表示不确定、无安全候选或选项无效。非零退出时丢弃本次结果。
- 旅行例原定 16:25，截止 16:00，缓冲 10 分钟，建议 15:50。会议例 09:30 和讲者忙时重叠，10:00 可以开始，10:30 更符合主持人偏好且不碰 11:00 固定议程。
