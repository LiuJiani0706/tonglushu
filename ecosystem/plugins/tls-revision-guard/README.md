# 预约保护与行程顺延

检查单项调整有没有误动预约。改约已确认时，按停留和路程顺延后续站点，遇到固定项或信息缺口就停下。

第一项工具核对单条变更，仅支持单个事项的同日改时或移除。提交前由宿主读取可信版本、原表、已确认预约来源和用户意图。预约来源或状态任一命中即锁定。实际改签、退订、跨日、整表重排请另走业务流程。sources 的顺序也会比较。

blocked 表示有问题，review 表示可交人复核。changed 只记录内容或增删变化，单独换序见 unexpected_sequence。工具只核对输入中的字段，不判断交通、时间冲突或真实身份，也不处理签约与发布。宿主仍须独立校验权限和最新版本。

第二项工具用于预约已在外部变更并由用户核实之后。调用方提供已确认的起点和当天后续原始顺序，自行核实日期、凭证与锁定状态。仅推迟被前站影响的相邻站点。遇到已有空档或锁定项就停下。needs_data 时列出已知部分的建议，须先核实缺失数据。跨日或赶不上固定项时返回 blocked 并清空建议。不会改预约、调用商家或写回计划。此工具按项目规则独立实现，增加了固定站点的缺口提示，未复刻原项目的完整改签流程。

## 独立验证

在 Python 3.12 的独立虚拟环境中进入本目录，安装依赖后运行合成案例。

~~~sh
python -m pip install -r requirements.txt
python -B check.py
~~~

本包按 JiuwenSwarm 的 Plugin 格式组织，验证环境为 workswarm 0.2.10。运行时无需同路书账号、数据库、模型、地图密钥或联网。安装依赖需要可用的包来源。

每个工具均可用 await tool.invoke(inputs) 调用。success 为 false 时停止使用结果。成功只表示计算完成，具体判断见 result。所有示例的 expect 仅列出必须匹配的字段。工具不回写任何业务数据。

## 接口与样例

### 局部变更核对

对比原计划和整份新草稿，检查是否只发生指定的同日改时或移除，保护已预订和已完成事项。

工具名为 `tls_check_revision`。[参数定义](schemas/tls_check_revision.json) · [可执行用例](examples/tls_check_revision.json)

~~~json
{
  "case": "只移动午茶时间",
  "inputs": {
    "current": [
      {
        "id": "A",
        "place": "展馆",
        "date": "2027-03-20",
        "time": "09:00",
        "state": "planned",
        "sources": [
          "ticket"
        ]
      },
      {
        "id": "B",
        "place": "午茶",
        "date": "2027-03-20",
        "time": "14:00",
        "state": "planned",
        "sources": []
      },
      {
        "id": "C",
        "place": "讲座",
        "date": "2027-03-20",
        "time": "16:00",
        "state": "booked",
        "sources": []
      }
    ],
    "proposed": [
      {
        "id": "A",
        "place": "展馆",
        "date": "2027-03-20",
        "time": "09:00",
        "state": "planned",
        "sources": [
          "ticket"
        ]
      },
      {
        "id": "B",
        "place": "午茶",
        "date": "2027-03-20",
        "time": "14:30",
        "state": "planned",
        "sources": []
      },
      {
        "id": "C",
        "place": "讲座",
        "date": "2027-03-20",
        "time": "16:00",
        "state": "booked",
        "sources": []
      }
    ],
    "version": 4,
    "base_version": 4,
    "booked_sources": [
      "ticket"
    ],
    "request": {
      "target": "B",
      "action": "move",
      "time": "14:30"
    }
  },
  "expect": {
    "success": true,
    "result": {
      "status": "review",
      "changed": [
        "B"
      ],
      "protected": [
        "A",
        "C"
      ],
      "reasons": [],
      "published": false
    }
  }
}
~~~

### 改约后顺延预演

从已确认的新时刻开始，按相邻停留和路程预演同日顺延。保护固定预约，标出信息缺口，发生冲突时撤回改动建议。

工具名为 `tls_preview_reflow`。[参数定义](schemas/tls_preview_reflow.json) · [可执行用例](examples/tls_preview_reflow.json)

~~~json
{
  "case": "故宫新预约，保持固定晚餐，末段交通未知",
  "inputs": {
    "date": "2027-03-20",
    "events": [
      {
        "id": "palace",
        "time": "10:00",
        "locked": true,
        "stay": 180
      },
      {
        "id": "hill",
        "time": "12:30",
        "locked": false,
        "stay": 45,
        "from_previous": 4
      },
      {
        "id": "park",
        "time": "13:30",
        "locked": false,
        "stay": 60,
        "from_previous": 14
      },
      {
        "id": "dinner",
        "time": "18:00",
        "locked": true
      }
    ]
  },
  "expect": {
    "success": true,
    "result": {
      "status": "needs_data",
      "changes": [
        {
          "id": "hill",
          "before": "12:30",
          "after": "13:04"
        },
        {
          "id": "park",
          "before": "13:30",
          "after": "14:03"
        }
      ],
      "stop_reason": "locked_unverified",
      "stopped_at": "dinner",
      "published": false
    }
  }
}
~~~

## 代码来源与边界

由同路书 proposals.py、domain.py、dynamic.py 的业务规则整理，使用 AI 辅助编写独立接口与用例。未引入真实行程和身份数据。仅供本地审核，公开许可见 [LICENSE.md](LICENSE.md)。
