# 同路书本机部署与评委体验指南

可直接[在线体验](https://tonglushu-review-live-lialab-d6gxgtcsud40c9392.webapps.tcloudbase.com/)。自行部署可参考[云端构建指南](../online/README.md)。以下步骤用于复现本机验收版，从项目仓库根目录执行。浏览器和服务端在同一台电脑运行，模型只访问本机 Ollama。安装依赖和首次获取模型需要网络。演示无需注册同路书账号、购买 API 调用额度或配置微信。

## 1. 准备环境

实测环境为 Apple 芯片 Mac、Python 3.12.14、可用的 Xcode Command Line Tools、Ollama 和 Chrome。推荐 macOS 14 以上，确保 Swift 编译器和 SDK 匹配。其他系统未用此锁文件验收。前端可以直接加载，手动体验无需 Node.js。

1. 安装并打开 [Ollama](https://ollama.com/download/mac)。若还没有编译工具，可先运行 `xcode-select --install`，等系统安装结束后继续。
2. 确认 `python3.12 --version`、`swiftc --version` 和 `ollama list` 可用。初次准备模型时执行下行。已安装同名模型可跳过。
   
   ```sh
   ollama pull qwen3:4b-instruct-2507-q4_K_M
   ```

3. 在干净的源码目录里建专用环境。完整依赖锁定 266 项，包含 openjiuwen 0.1.22、workswarm 0.2.10。仓库顶层的 requirements.txt 用于早期基础模式，不能替代下列安装。不要混用两套依赖。

```sh
set -e
python3.12 -m venv .venv
lock=docs/jiuwenswarm/full-macos-arm64.lock
bootstrap="$(mktemp)"
grep -E '^(packaging|setuptools)==' "$lock" > "$bootstrap"
.venv/bin/python -m pip install --require-hashes -r "$bootstrap"
.venv/bin/python -m pip install --require-hashes --no-build-isolation -r "$lock"
.venv/bin/python -m pip check
.venv/bin/uv pip check --python .venv/bin/python
bash scripts/build_vision.sh
bash scripts/start-local.sh
```

4. 等待服务就绪，打开 [本机同路书](http://127.0.0.1:19864)。访问 [状态页](http://127.0.0.1:19864/api/health) 应能看到 `ok` 和 `real_configured` 为 true，`planner` 为 `jiuwenswarm`。实际执行还需确认下方的模型记录。若端口占用，可传入另一个端口，如 `bash scripts/start-local.sh 19865`，相应更换浏览器地址。

启动脚本要求识图程序已编译，服务只监听本机。首次启动可能要加载模型。若编译出现 SDK 版本不兼容，请选择本机与编译器匹配的 SDK 并用 `SDKROOT` 指定。若报找不到模型，检查 Ollama 是否打开、模型全名是否一致，端口是否为 11434。使用临时 SQLite 数据库，每次启动新建一份。需要留存路书时先导出，再按 Control+C 停止。请勿在已有个人服务的窗口中操作。

## 2. 从一句话生成行程

1. 在空白浏览器点“创建旅行”，选北京，选择确定日期，开始和结束均填 2027 年 3 月 20 日。填昵称“小禾”，取名“北京一日游”。在进入偏好时选“先跳过，进入路书”。
2. 点“让 AI 推荐北京行程”，输入“只去北海公园、故宫、景山公园，走路为主，别绕路”，点“生成推荐草稿”。无需上传订单。演示时请走真实模型入口，选择模式时选“真实模型推理”。首页的示例路书仅供浏览。
3. 查看草稿中的步行估算和端点。展开执行记录，查看规划、核查工具和审核状态。可调整顺序，观察相邻路段重新计算。模型输出可能变化，未确认的信息须复核。
4. 点“检查并发布”，查看待核事项，再点“审核并发布”。阅读并接受演示风险后，发布正式版并导出。草稿和正式版分开保存。

## 3. 双人复现视频场景

视频从已有的虚构正式版开始。可用普通窗口和无痕窗口分别模拟组织者和同行人，在第二个窗口通过邀请加入。两位评委轮流操作时保留同一个服务进程，避免两个标签页共享同一身份。请使用虚构资料。

| 北京慢游，2031 年 4 月 4 日 | 初始时刻 | 停留 | 状态 |
|---|---|---|---|
| 故宫博物院 | 09:00 | 180 分钟 | 已预订 |
| 景山公园 | 12:30 | 45 分钟 | 可调整 |
| 北海公园 | 13:30 | 60 分钟 | 可调整 |
| 晚餐 | 18:00 | 60 分钟 | 已预订，地点未定 |

- 行程日期选 4 月 4 日至 5 日，四站都放第一天。确认资料后用“四站全部保留，不要改时间，步行”整理并发布第一版。浏览器自动复现脚本也能从空白库生成相同的起始旅行。
- 在故宫点“预约已变更”，改为 10:00，写“已核对最新票面”并勾选确认。此处模拟票已在外部改签成功。另一窗口应提示旧预约失效。
- 选“AI 调整后续”，起点选故宫，输入“按新预约顺延后面的行程，晚餐别动”。核对景山 13:04、北海 14:03、晚餐 18:00。末段缺具体餐厅位置，必须保留待核提示。
- 检查后发布 v2。让同行人刷新并对照新时间。导出路书，查看预约变更、站间路程和未知项。若触发体力或最早出发时间冲突，须由相关成员本人处理后再发布。

## 4. 自动复测（可选）

在另一个干净的源码副本使用上面的 Python 环境。浏览器自动化另需 Node.js、npm 和本机 Chrome。脚本自行启动临时服务并使用虚构数据。无需先打开正式演示页面。测试目录必须为新目录。

```sh
npm ci
npm run check
export TLS_CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
check="$(mktemp -d)"
JIUWENSWARM_DATA_DIR="$check/platform" JIUWENSWARM_CONFIG_URL=off OTEL_ENABLED=false .venv/bin/python -B -m pytest -q tests
.venv/bin/python -B scripts/check_trip_changes_browser.py "$check/booking"
.venv/bin/python -B scripts/check_target_browser.py "$check/target"
.venv/bin/python -B scripts/check_route_browser.py "$check/routes"
```

浏览器脚本会断言真实推理模式、调用轨迹、发布和下载结果。第一条浏览器脚本中的 move 场景对应视频，保存 v2.md、verified.json 和关键页面。后两条检查错误目标及多城路线。自动操作记录与真人体验分开统计。

## 数据与服务边界

内置样例、六城资料和步行/驾车路网快照随源码提供。启动脚本关闭外部地点查询，识图使用 Apple Vision，模型指向 `http://127.0.0.1:11434/v1`。本地兼容接口使用固定占位值，无需填写真实密钥。不要把本机演示服务开放到公网。无实时票务、改签、支付、实时路况或微信推送。
