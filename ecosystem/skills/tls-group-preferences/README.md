# 多人偏好与冲突协调

1.0.0 本地候选。提取自同路书 coordination.py，保留按人整理偏好、愿望关联、预算折算及分歧检测。独立版仅接受当前成员和候选安排，使用精确饮食标签匹配，无数据库、账号或外部服务。AI 辅助整理了接口、说明和样例。

## 验证

使用 Python 3.12 标准库，在本目录运行。

~~~sh
python3 -I -S scripts/assess.py < examples/trip.json
python3 -I -S scripts/assess.py < examples/meeting.json
python3 -I -S scripts/checks.py
~~~

## 数据约定

| 字段 | 填法 |
|---|---|
| start、end | YYYY-MM-DD，含首尾日，最多 366 天 |
| members | 2 至 16 人，每个人提供唯一 id 和 preferences 对象。可用空对象表示尚未提供偏好 |
| items | 0 至 80 项，每项含唯一 id、place 和从 1 起算的 day。可选 time 为 HH:MM，cancelled 为布尔值 |
| earliest_start、max_stops | 最早出发时刻 HH:MM、每天最多几站的正整数 |
| budget、budget_scope | 预算以元为单位，填非负数字字符串，精确到分。口径可填个人日均、全队日均、个人总额、全队总额、不确定。两字段同时填或同时省略 |
| wish、pace、limits | 想去的单个地点全名、节奏、其他限制。逐条记录，后两者不自动比较 |
| interests、avoid、diet | 使用顿号或逗号分隔的明确标签。兴趣与回避逐词匹配。仅提示素食与烤肉、烤鸭、牛排标签并存的情形 |

表格后四行均在成员的 preferences 内。代号以英文字母或数字开头，可含英文句点、横线或下划线，最长 48 个字符。输入不超过 80000 字节。成员和站点代号分别去重。预算比较先把日均乘天数，再把全队额除人数。只比较已明确口径的最高与最低人均总额，差额至少一分才提示。没有核价或自动分账。

成功输出 requirements、findings、missing、ask_individually 和 published。最后一项始终为 false。ask_individually 仅列出触发最早出发或最多站数限制的成员。已取消事项不计站数，不关联愿望。时间缺失的仍计入站数。

[旅行样例](examples/trip.json) 会提示 5 类分歧。[会议样例](examples/meeting.json) 会指出 M 的时间限制和待补时间。许可状态见 [LICENSE.md](LICENSE.md)。
