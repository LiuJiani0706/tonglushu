"""同路书 · 改约后顺延预演。独立只读工具。"""

from copy import deepcopy
import json
from jsonschema import Draft202012Validator
from openjiuwen.core.foundation.tool import Tool, ToolCard


def ensure(condition: bool, message: str) -> None:
    """Reject inconsistent inputs before applying scheduling rules."""
    if not condition:
        raise ValueError(message)


def unique(values: list, label: str) -> None:
    """Check identity fields before building a dictionary."""
    ensure(len(values) == len(set(values)), label + "不能重复")


from datetime import date


def minute(clock):
    h, m = map(int, clock.split(":"))
    return h * 60 + m


def run(data):
    """Keep the supplied anchor intact and propagate only its same-day delays."""
    date.fromisoformat(data["date"])
    rows = data["events"]
    unique([r["id"] for r in rows], "站点编号")
    ensure("time" in rows[0], "请先确认起点时刻")
    ensure("from_previous" not in rows[0], "首站不应给出前一段交通")
    for row in rows:
        for field in ("stay", "from_previous"):
            if field in row:
                ensure(type(row[field]) is int, "分钟须为整数")
    changes = []

    def finish(reason, point=None, status=None, shortfall=None):
        return dict(
            status=status or ("review" if changes else "unchanged"),
            changes=[] if status == "blocked" else changes,
            stop_reason=reason,
            stopped_at=point,
            shortfall=shortfall,
            published=False,
        )

    for prev, cur in zip(rows, rows[1:]):
        p = cur["id"]
        if cur["locked"]:
            if not all(("time" in cur, "stay" in prev, "from_previous" in cur)):
                return finish("locked_unverified", p, "needs_data")
            gap = (
                minute(prev["time"])
                + prev["stay"]
                + cur["from_previous"]
                - minute(cur["time"])
            )
            if gap > 0:
                return finish("locked_conflict", p, "blocked", gap)
            return finish("locked", p)
        if "time" not in cur:
            return finish("missing_clock", p, "needs_data")
        if "stay" not in prev or "from_previous" not in cur:
            return finish("missing_duration", p, "needs_data")
        soonest = minute(prev["time"]) + prev["stay"] + cur["from_previous"]
        if soonest >= 1440:
            return finish("next_day", p, "blocked")
        if soonest <= minute(cur["time"]):
            return finish("slack", p)
        new = f"{soonest//60:02}:{soonest%60:02}"
        changes.append(dict(id=p, before=cur["time"], after=new))
        cur["time"] = new
    return finish("end")


class TlsPreviewReflowTool(Tool):
    """从已确认的新时刻开始，按相邻停留和路程预演同日顺延。保护固定预约，标出信息缺口，发生冲突时撤回改动建议。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="tls_preview_reflow",
                name="tls_preview_reflow",
                description="从已确认的新时刻开始，按相邻停留和路程预演同日顺延。保护固定预约，标出信息缺口，发生冲突时撤回改动建议。",
                input_params={
                    "type": "object",
                    "description": "同日局部顺延",
                    "properties": {
                        "date": {
                            "type": "string",
                            "description": "当地日期",
                            "minLength": 1,
                            "maxLength": 10,
                            "pattern": "^\\d{4}-\\d\\d-\\d\\d$",
                        },
                        "events": {
                            "type": "array",
                            "description": "从已确认的新起点开始，按原访问顺序列出后续站点",
                            "minItems": 2,
                            "maxItems": 32,
                            "items": {
                                "type": "object",
                                "description": "单日顺序中的一站",
                                "properties": {
                                    "id": {
                                        "type": "string",
                                        "description": "站点编号",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "locked": {
                                        "type": "boolean",
                                        "description": "已订、完成或要求保留时填真",
                                    },
                                    "time": {
                                        "type": "string",
                                        "description": "现有开始时刻，首项必须填写",
                                        "minLength": 1,
                                        "maxLength": 5,
                                        "pattern": "^(?:[01]\\d|2[0-3]):[0-5]\\d$",
                                    },
                                    "stay": {
                                        "type": "integer",
                                        "description": "确认停留时间，分钟",
                                        "minimum": 1,
                                        "maximum": 1440,
                                    },
                                    "from_previous": {
                                        "type": "integer",
                                        "description": "从上一站抵达所需分钟，未知则省略",
                                        "minimum": 1,
                                        "maximum": 1440,
                                    },
                                },
                                "required": ["id", "locked"],
                                "additionalProperties": False,
                            },
                        },
                    },
                    "required": ["date", "events"],
                    "additionalProperties": False,
                },
            )
        )
        self._validator = Draft202012Validator(self.card.input_params)

    async def invoke(self, inputs: dict, **kwargs) -> dict:
        """Run with an isolated copy. Read success before inspecting result."""
        try:
            if len(json.dumps(inputs, ensure_ascii=False, allow_nan=False)) > 80000:
                raise ValueError("输入过长")
            problem = next(self._validator.iter_errors(inputs), None)
            if problem is not None:
                return {
                    "success": False,
                    "error": "字段不合约",
                    "field": problem.json_path,
                    "rule": problem.validator,
                }
            result = run(deepcopy(inputs))
            return {"success": True, "result": result}
        except (
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            ArithmeticError,
            RecursionError,
        ) as error:
            return {
                "success": False,
                "error": (
                    str(error)[:200]
                    if isinstance(error, ValueError)
                    else "输入值不符合业务约束"
                ),
            }
        except Exception:
            return {"success": False, "error": "工具执行失败，结果不可用"}

    async def stream(self, inputs: dict, **kwargs):
        """Yield one complete result without incremental decisions."""
        yield await self.invoke(inputs, **kwargs)
