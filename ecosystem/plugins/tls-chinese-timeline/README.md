# 中文日程指令核对

在给定日程内区分日期、时段和钟点，核对“第二站”等指代，拒绝含糊的改动，保留未指定时刻。

不传 selected 时，按完整名称和显式日期识别限制，未指定日的沿用候选所在日。只给时段不会补出钟点。已排时刻不被静默覆盖。

传 selected 时只解析一项，支持同日指定时刻、提前或推迟整数分钟或半小时、取消。未确定的语言请结合原文再次询问。该工具按规则识别，不能保证理解所有中文意图。proposal 只供人工复核，不能作为执行取消或修改的授权。

## 独立验证

在 Python 3.12 的独立虚拟环境中进入本目录，安装依赖后运行合成案例。

~~~sh
python -m pip install -r requirements.txt
python -B check.py
~~~

本包按 JiuwenSwarm 的 Plugin 格式组织，验证环境为 workswarm 0.2.10。运行时无需同路书账号、数据库、模型、地图密钥或联网。安装依赖需要可用的包来源。

每个工具均可用 await tool.invoke(inputs) 调用。success 为 false 时停止使用结果。成功只表示计算完成，具体判断见 result。所有示例的 expect 仅列出必须匹配的字段。工具不回写任何业务数据。

## 接口与样例

### 中文时间与目标解析

把明确的中文日期、时段、钟点绑定到具名事项。调整时按原时间线校验所选站点，遇到歧义请用户澄清。

工具名为 `tls_parse_timeline`。[参数定义](schemas/tls_parse_timeline.json) · [可执行用例](examples/tls_parse_timeline.json)

~~~json
{
  "case": "时刻",
  "inputs": {
    "start": "2027-03-20",
    "end": "2027-03-21",
    "items": [
      {
        "id": "park",
        "place": "景山公园",
        "day": 1
      }
    ],
    "text": "第二天下午三点半去景山公园"
  },
  "expect": {
    "success": true,
    "result": {
      "status": "parsed",
      "assignments": {
        "park": {
          "time": "15:30",
          "day": 2,
          "date": "2027-03-21"
        }
      }
    }
  }
}
~~~

## 代码来源与边界

由同路书 request_times.py、proposals.py 的业务规则整理，使用 AI 辅助编写独立接口与用例。未引入真实行程和身份数据。仅供本地审核，公开许可见 [LICENSE.md](LICENSE.md)。
