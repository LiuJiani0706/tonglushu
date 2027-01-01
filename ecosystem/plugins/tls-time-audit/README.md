# 到场与日程衔接核查

核对多份截止依据和预约日期，算出最晚到场时间，再检查相邻交通与跨日活动重叠，标出资料缺口。

输入须由调用方提供。日期使用 YYYY-MM-DD，时间需精确到分钟并带 UTC 偏移。证据只在编号有效且 valid 为真时参与计算。截止时刻或时区口径不同会要求核对。

行程列表按实际时间排序。缺车程或停留时长时只报告已知的最低缺口，不做可行承诺。一次重叠可能同时触发两条规则，以较大的缺口为准，不可相加。只检查相邻交通。

## 独立验证

在 Python 3.12 的独立虚拟环境中进入本目录，安装依赖后运行合成案例。

~~~sh
python -m pip install -r requirements.txt
python -B check.py
~~~

本包按 JiuwenSwarm 的 Plugin 格式组织，验证环境为 workswarm 0.2.10。运行时无需同路书账号、数据库、模型、地图密钥或联网。安装依赖需要可用的包来源。

每个工具均可用 await tool.invoke(inputs) 调用。success 为 false 时停止使用结果。成功只表示计算完成，具体判断见 result。所有示例的 expect 仅列出必须匹配的字段。工具不回写任何业务数据。

## 接口与样例

### 到场截止核查

有明确截止依据时检查错日、缓冲不足、来源分歧及最晚可到时间。缺少到达时刻或可信依据时保留未知。

工具名为 `tls_check_arrival`。[参数定义](schemas/tls_check_arrival.json) · [可执行用例](examples/tls_check_arrival.json)

~~~json
{
  "case": "晚到且缺缓冲",
  "inputs": {
    "arrival": "2027-03-20T16:25+08:00",
    "evidence": [
      {
        "id": "venue",
        "valid": true,
        "cutoff": "2027-03-20T16:00+08:00"
      }
    ],
    "buffer_minutes": 10
  },
  "expect": {
    "success": true,
    "result": {
      "verdict": "conflict",
      "margin_minutes": -25,
      "safe_margin_minutes": -35,
      "latest_safe_arrival": "2027-03-20T15:50+08:00"
    }
  }
}
~~~

### 活动与交通衔接

按开始时间顺序核查活动重叠、相邻交通余量及缺失信息。返回每对事项的已知最小缺口，重叠与交通缺口不能累加。

工具名为 `tls_audit_transfers`。[参数定义](schemas/tls_audit_transfers.json) · [可执行用例](examples/tls_audit_transfers.json)

~~~json
{
  "case": "停留与步行时间不足",
  "inputs": {
    "events": [
      {
        "id": "museum",
        "start": "2027-03-20T09:00+08:00",
        "stay": 180
      },
      {
        "id": "park",
        "start": "2027-03-20T10:00+08:00",
        "from_previous": 4
      }
    ]
  },
  "expect": {
    "success": true,
    "result": {
      "verdict": "conflict",
      "conflicts": [
        {
          "from": "museum",
          "to": "park",
          "reason": "overlap",
          "shortfall": 120
        },
        {
          "from": "museum",
          "to": "park",
          "reason": "transfer",
          "shortfall": 124
        }
      ]
    }
  }
}
~~~

## 代码来源与边界

由同路书 entry_window.py、timing.py 的业务规则整理，使用 AI 辅助编写独立接口与用例。未引入真实行程和身份数据。仅供本地审核，公开许可见 [LICENSE.md](LICENSE.md)。
