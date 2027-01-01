# 六城站间路线

适用于 2027-01-01 本地快照。新建六城旅行后选择 AI 推荐，填写例如“只去北海公园、故宫、景山，全程步行，尽量别绕路”。也可以在已有地点的真实整理中要求“保留全部地点，步行，优化路线”。只调整一站时不触发全日重排。

## 使用与限制

- 站间方式默认按文字识别，也可以用选择框明确指定。步行街是地名的一部分。“坐地铁”“骑行”不会替换成驾车用时。涉及三潭印月或鼓浪屿跨岛时提示核对船班。公交、地铁、骑行和渡轮均未接入实时数据。
- 自动模式下，通常 1,500 米内优先步行，有少走路需求时改为 500 米。超过该距离优先考虑驾车。没有可靠车程时，一般需求可回看 3 公里内的步行路线，少走路需求保留未知。选择步行或驾车时不静默换模式。地标端点、上下车位置、临时管制、园内路线和无障碍条件需核实。
- 使用同一目的地的具名公共地标。登记了私人坐标、地点不能明确匹配、同名分店不明时，不用其他地点强行代入。片区、村落和大型景区采用资料标明的参考点。故宫分午门入和神武门出。已确认且适用于同一日期、同一出发站及到达站的路程分钟数优先，不推断其距离或交通方式。
- 行程页可展开路段，查看端点名称、查询时刻和距离路网端点的偏移。合计只统计同一天有效相邻站，分段时间向上取整后相加。资料不足会显示待核段数，整天都无数据时不展示 0 分钟。换日、改名、取消和调整顺序会重新建立相邻关系。编辑页可以将同日无固定时刻的站点上移，已确定时刻依然优先。
- 真实规划的顺序为模型选点、同路书按规则排程、审核智能体调用 inspect_schedule、服务端复核、组织者确认发布。已有地点整理沿用原有先审核、再提议的流程，服务端对最终方案重新计算。新路线不会改写已发布版本。修改后若未处理冲突，仍需明确接受才能发布。

## 实现

新增资料是独立的地图数据库，未改六城旅游资料原文。运行时只读本地文件，不向地图服务发送用户行程、订单、地点或坐标。路网文件损坏、来源点位校验不一致或没有可靠路段时保留未知。

| 文件 | 用途 |
| --- | --- |
| [route_points.json](../backend/catalog/route_points.json) | 77 个可排地点的公开参考点、OSM 对象编号和地图时间，另含故宫出口 |
| [route_atlas.json](../backend/catalog/route_atlas.json) | 按城市和交通方式划分的有向表，记录距离米数、秒数、起终端偏移米数。包含来源响应校验值与查询时间 |
| [build_route_atlas.py](../scripts/build_route_atlas.py) | 由存档还原表并校验查询参数、地标顺序和内容，默认离线运行 |
| [routing.py](../backend/routing.py) | 地标匹配、出行意图解析、相邻段估算、同日排序和合计 |
| [timing.py](../backend/timing.py) | 结合已确认停留时间或景点估算下限，检查指定时刻是否赶得上 |

同路书在同一片区补点时考察站间耗时，较短路段优先。按天比较最多 7 站的可行排列。比较的是当天已选的地点，不跨天移动。明确的顺序、固定时间和预约优先，已指定游览时段或地点无法匹配时保守保留顺序。夜景尽量放到当天最后。缺失数据不会记成零成本。时间优先时使用路网秒数，自动模式为每次用车附加 8 分钟的排序权重，减少短途频繁叫车。此权重不代表实测等车时间，不计入展示的车程。用户要求少绕路时优先比较总米数。这些阈值是产品默认值，可以按实际体验进一步校准。

## 数据和复测

地图数据库来自 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。[纠正地图](https://www.openstreetmap.org/fixthemap)。地标查询使用 [Overpass](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html)，路线来自 [FOSSGIS 运行的 OSRM](https://routing.openstreetmap.de/about.html)。参照 [OSRM Table 接口](https://project-osrm.org/docs/v5.24.0/api/#table-service)，每个方向获取该配置下最快路线的距离和时长。它们是路网估算，无法还原指定出行日的实际车流。步行端点偏移超过 200 米、驾车超过 350 米或步行超过 30 公里的数据不采用。筛除无效、零长度或明显异常的结果。公共服务仅用于本次低频资料核对，未作为在线应用的后台依赖。

在完整 Python 环境、已配置本机模型及 Playwright 浏览器的项目目录运行。脚本自行启动临时回环服务，不访问线上旅行。每次使用未占用的输出路径。

```sh
python -B scripts/build_route_atlas.py ../../同路书/phase8/evidence/osrm --check
python -B -m pytest -q tests
python -B scripts/check_routes.py routes.jsonl --rounds 3
python -B scripts/check_route_changes.py edits.jsonl --rounds 3
python -B scripts/check_route_browser.py mobile-routes
python -B scripts/check_cities.py cities.jsonl --rounds 3
python -B scripts/check_cities_browser.py mobile-cities
```

可设置 TLS_CHROME 使用本机 Chrome。若需更新快照，必须重新核实各点、入口和分店，并核对授权与服务使用条件。不要将测试用公共服务改成生产批量请求。
