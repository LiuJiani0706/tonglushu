# 多站路线排序

用自备路程表比较单日站点顺序，保留指定首末站、固定站位和步行偏好。缺失的方向单独列出。

仅比较同一天的单向开放路径，不添加往返段。输入为调用者提供的编号、分钟和米数。不会查询定位、地图或实时交通，也不保证符合预约时刻，时间可行性请另行核对。

自动模式一般优先选 1500 米内步行，少走路时改为 500 米。其余优先有数据的车程。一般模式无车程时回看 3000 米以内的步行。自动模式每段用车给排序增加 8 分钟权重，结果中的实际分钟不含权重。

complete 表示所有符合固定位置约束的排列均有完整数据。partial 表示仅在有资料的排列里选出当前最佳方案。unknown 表示缺少连贯路段。constraint_conflict 表示固定站位与首末条件无法同时实现。

## 独立验证

在 Python 3.12 的独立虚拟环境中进入本目录，安装依赖后运行合成案例。

~~~sh
python -m pip install -r requirements.txt
python -B check.py
~~~

本包按 JiuwenSwarm 的 Plugin 格式组织，验证环境为 workswarm 0.2.10。运行时无需同路书账号、数据库、模型、地图密钥或联网。安装依赖需要可用的包来源。

每个工具均可用 await tool.invoke(inputs) 调用。success 为 false 时停止使用结果。成功只表示计算完成，具体判断见 result。所有示例的 expect 仅列出必须匹配的字段。工具不回写任何业务数据。

## 接口与样例

### 有向站间排序

输入单日 2 至 7 站与有方向的路程表，按给定位置限制和出行方式比较距离或耗时。资料不全时标明已比较的范围。

工具名为 `tls_order_stops`。[参数定义](schemas/tls_order_stops.json) · [可执行用例](examples/tls_order_stops.json)

~~~json
{
  "case": "方向决定次序",
  "inputs": {
    "stops": [
      "B",
      "A",
      "C"
    ],
    "edges": [
      {
        "origin": "A",
        "destination": "B",
        "mode": "foot",
        "minutes": 3,
        "meters": 200
      },
      {
        "origin": "B",
        "destination": "A",
        "mode": "foot",
        "minutes": 15,
        "meters": 1100
      },
      {
        "origin": "A",
        "destination": "C",
        "mode": "foot",
        "minutes": 13,
        "meters": 900
      },
      {
        "origin": "C",
        "destination": "A",
        "mode": "foot",
        "minutes": 26,
        "meters": 1800
      },
      {
        "origin": "C",
        "destination": "B",
        "mode": "foot",
        "minutes": 17,
        "meters": 1200
      },
      {
        "origin": "B",
        "destination": "C",
        "mode": "foot",
        "minutes": 5,
        "meters": 300
      }
    ],
    "mode": "foot",
    "priority": "distance"
  },
  "expect": {
    "success": true,
    "result": {
      "status": "complete",
      "order": [
        "A",
        "B",
        "C"
      ],
      "meters": 500,
      "minutes": 8,
      "compared_orders": 6
    }
  }
}
~~~

## 代码来源与边界

由同路书 routing.py 的业务规则整理，使用 AI 辅助编写独立接口与用例。未引入真实行程和身份数据。仅供本地审核，公开许可见 [LICENSE.md](LICENSE.md)。
