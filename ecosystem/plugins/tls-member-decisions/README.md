# 多人草稿独立确认核查

逐人核对指定草稿的回复，识别替他人作答、重复答复、过期和跨版本回复，区分仍待确认和已明确拒绝。

本工具仅汇总可信宿主提供的某一轮应答记录。适用于同一发出时间和截止时间、每人一个问题的场景。时间精确到分钟且含时区，截止时刻起不再接收。时限内已作出的有效回复到期后仍保留。

宿主必须自行验明身份，提供完整应答清单、真实回复时间与草稿状态。仅凭模型输入无法识别冒名。工具不发起提问、不接收或保存决定、不发布。all_accepted 仅说明清单内的答复齐备。

先看 status。stale 表示整版失效。invalid 表示出现异常记录，errors 的 index 从零开始，重复问题的所有答复都要人工复核。其余依次区分 rejected、expired、waiting 和 all_accepted。groups 列出各类成员代号。

## 独立验证

在 Python 3.12 的独立虚拟环境中进入本目录，安装依赖后运行合成案例。

~~~sh
python -m pip install -r requirements.txt
python -B check.py
~~~

本包按 JiuwenSwarm 的 Plugin 格式组织，验证环境为 workswarm 0.2.10。运行时无需同路书账号、数据库、模型、地图密钥或联网。安装依赖需要可用的包来源。

每个工具均可用 await tool.invoke(inputs) 调用。success 为 false 时停止使用结果。成功只表示计算完成，具体判断见 result。所有示例的 expect 仅列出必须匹配的字段。工具不回写任何业务数据。

## 接口与样例

### 多人确认状态复核

核对每人一次的答复记录，按问题、成员、草稿、批次、版本和截止时间检查，列出未回复者和异常记录。

工具名为 `tls_check_receipts`。[参数定义](schemas/tls_check_receipts.json) · [可执行用例](examples/tls_check_receipts.json)

~~~json
{
  "case": "另一人尚未答复",
  "inputs": {
    "draft": "draft2",
    "run": "run2",
    "version": 2,
    "stale": false,
    "issued": "2027-03-19T12:00+08:00",
    "expires": "2027-03-20T12:00+08:00",
    "as_of": "2027-03-19T16:00+08:00",
    "questions": [
      {
        "id": "q1",
        "member": "A"
      },
      {
        "id": "q2",
        "member": "B"
      }
    ],
    "receipts": [
      {
        "draft": "draft2",
        "run": "run2",
        "version": 2,
        "question": "q1",
        "actor": "A",
        "at": "2027-03-19T13:30+08:00",
        "decision": "accept"
      }
    ]
  },
  "expect": {
    "success": true,
    "result": {
      "status": "waiting",
      "groups": {
        "accept": [
          "A"
        ],
        "waiting": [
          "B"
        ]
      },
      "published": false
    }
  }
}
~~~

## 代码来源与边界

由同路书 decisions.py 的业务规则整理，使用 AI 辅助编写独立接口与用例。未引入真实行程和身份数据。仅供本地审核，公开许可见 [LICENSE.md](LICENSE.md)。
