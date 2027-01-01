# 六城行程推荐

资料版本为 2027-01-01。新建北京、上海、成都、杭州、大理、厦门旅行，组织者在发布前可点“让 AI 推荐…行程”。可以先跳过填偏好，直接写想法。已填写同行人偏好时也可留空使用偏好。已有地点整理和正式版调整继续走各自的入口。

## 运行条件

- 使用原有 Python 后端与 H5。真实模型配置沿用项目设置，规划器选择 `TLS_PLANNER=jiuwenswarm`。启动环境需要已安装 openJiuwen、JiuwenSwarm 及 SwarmFlow。只给前端替换静态文件无法开启新的后端能力。
- 默认使用 `backend/catalog/cities.json`。项目负责人授权使用本批资料，界面显示“项目资料”。未逐条人工复核，资料日期不代表开放日。不得据此生成已预订标记。服务不会自动读取浏览器的勾选记录，也不会自动拉取新版本。
- 原北京单城与六城审核表依然可通过 `TLS_BEIJING_REVIEW` 显式指定。此设置只覆盖北京。只接受通过项，损坏或无有效项时禁止回退。单独打开 `TLS_BEIJING_PREVIEW=1` 可检查旧版北京试用及用户勾选流程，审核表优先。五个其他城市继续使用项目快照。
- 资料更新时比对原文件，检查编号、名称、标签、字段和时效。同步检查 `backend/city_catalog.py` 中的分城市别名与主题注释，以及北京旧快照里的搜索标签。对增减或重排过的编号逐一适配，复跑下面的验收。资料变更会改变城市版本，首版草稿发布前重新比对，历史正式版保留原依据。

## 接口与职责

1. `GET /api/health` 的 `city_catalogs` 按中文城市名提供地点数、餐饮灵感数、组合路线数、资料日期、状态及版本。`beijing_catalog` 保留兼容。
2. 原有旅行操作接口传 `op=generate`、`mode=real`、`strategy=city`、`text`、`catalog_revision` 和本次操作的去重键。城市取自旅行，不能从正文切换。`strategy=beijing` 仅兼容北京。试用模式才需要 `allow_preview=true`。其余城市仍可使用已有地点整理。
3. 后端从本城可用资料出发，筛除限制项。只把组合路线中能对应至少两个可选点的部分提供给规划智能体。对同一片区的搭配进行加权。未能准确对应的部分不额外建站。模型给出候选编号排序，系统再执行上限、日期、指定安排、同片区和偏好规则。烤鸭、熊猫、非遗和夜景等兴趣有唯一匹配时，若模型漏选，资料库可补足符合约束的选项。保留真实模型排序 `discovery.ranked`，补选编号另记在 `discovery.catalog_matches`，该地点的模型排名为 0。点名地点也无模型排名。
4. 规划和审核通过 SwarmFlow 串联，审核智能体调用 `inspect_schedule`。服务端检查结果后才能存为草稿。生成错误不覆盖上一稿。组织者审核后才能发布。修改地点后不沿用原地点来源，修改日程会清空旧的建议时段。
5. 结果的 `ideas` 以行程条目 ID 为键。每条附城市、资料编号、日期、片区、建议、待核对项、来源和摘要标记。25 项未定位美食只作 `food_tip`，不加入站点或计时。用户明确要求只选餐厅而库中没有具体门店时会请求补充信息。饮食限制触发时暂停自动推荐餐饮。
6. 建议时段仅用于可自由安排的日期。明确指定时刻和已有预约优先。常规闭馆日不自动安排，用户点名时保留并提示。限期展览要求出行起止日期均在资料有效期内，未定日期或跨有效期时暂不使用。开放、余票、地址、路程、步行量与预算需再次核实。

## 本机复测

在项目目录下选用装有完整依赖的 Python。设置 `PYTHON_DOTENV_DISABLED=1`，本地 Ollama 提供 `qwen3:4b-instruct-2507-q4_K_M`，浏览器使用 Playwright 和本地 Chromium 或通过 `TLS_CHROME` 指定 Chrome 可执行文件。以下脚本使用临时数据库、独立团队会话、合成资料及本机服务。每次传入未使用过的日志路径。

```sh
python -B -m pytest -q tests
python -B scripts/check_cities.py cities.jsonl --rounds 3
python -B scripts/check_cities_browser.py browser-cities --rounds 3
python -B scripts/check_city_edges.py changes.jsonl --rounds 3
python -B scripts/check_beijing_reviews.py reviews.jsonl
```

六城脚本的三轮分别侧重旅行动机、日期时刻和饮食限制。浏览器测试切换三种手机宽度并实际下载正式版，检查下载文件与后端发布版本一致。审批表测试只在临时目录使用合成状态，不能用作用户审核证明。
