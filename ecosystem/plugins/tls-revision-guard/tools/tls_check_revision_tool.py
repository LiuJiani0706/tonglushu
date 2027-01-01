"""同路书 · 局部变更核对。独立只读工具。"""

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


def run(data: dict) -> dict:
    """Compare the complete proposed view against the single permitted edit."""
    old, new = data["current"], data["proposed"]
    desired = data["request"]
    target = desired["target"]
    for rows in (old, new):
        unique([row["id"] for row in rows], "事项编号")
        for row in rows:
            date.fromisoformat(row["date"])
            unique(row["sources"], "来源编号")
    for field in ("version", "base_version"):
        ensure(type(data[field]) is int, "版本号必须为整数")
    unique(data["booked_sources"], "预约来源编号")
    remove = desired["action"] == "remove"
    ensure(("time" in desired) != remove, "改时必须给出时间，删除时不能附时间")
    previous = {row["id"]: row for row in old}
    after = {row["id"]: row for row in new}
    protected = {
        k
        for k, v in previous.items()
        if v["state"] not in {"planned", "candidate"}
        or set(v["sources"]).intersection(data["booked_sources"])
    }
    changed = [k for k in previous if previous[k] != after.get(k)] + [
        k for k in after if k not in previous
    ]
    problems = []
    if data["version"] != data["base_version"]:
        problems.append("stale_version")
    if target not in previous:
        problems.append("target_missing")
    if target in protected or protected.intersection(changed):
        problems.append("protected")
    if any(k != target for k in changed):
        problems.append("outside_scope")
    expected = [v for k, v in previous.items() if not (remove and k == target)]
    if not remove:
        expected = [
            dict(v, time=desired["time"]) if v["id"] == target else v for v in expected
        ]
    if [v["id"] for v in expected] != list(after):
        problems.append("unexpected_sequence")
    if expected != new:
        problems.append("request_mismatch")
    if not new:
        problems.append("empty_plan")
    if not changed and old == new:
        problems.append("no_change")
    return dict(
        status="blocked" if problems else "review",
        reasons=problems,
        changed=changed,
        protected=[k for k in previous if k in protected],
        published=False,
    )


class TlsCheckRevisionTool(Tool):
    """对比原计划和整份新草稿，检查是否只发生指定的同日改时或移除，保护已预订和已完成事项。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="tls_check_revision",
                name="tls_check_revision",
                description="对比原计划和整份新草稿，检查是否只发生指定的同日改时或移除，保护已预订和已完成事项。",
                input_params={
                    "type": "object",
                    "description": "局部变更复核",
                    "properties": {
                        "current": {
                            "type": "array",
                            "description": "宿主提供的完整当前计划",
                            "minItems": 1,
                            "maxItems": 48,
                            "items": {
                                "type": "object",
                                "description": "带原始来源的事项",
                                "properties": {
                                    "id": {
                                        "type": "string",
                                        "description": "事项编号",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "place": {
                                        "type": "string",
                                        "description": "地点或会议名称",
                                        "minLength": 1,
                                        "maxLength": 80,
                                        "pattern": "\\S",
                                    },
                                    "date": {
                                        "type": "string",
                                        "description": "当地日期",
                                        "minLength": 1,
                                        "maxLength": 10,
                                        "pattern": "^\\d{4}-\\d\\d-\\d\\d$",
                                    },
                                    "time": {
                                        "type": "string",
                                        "description": "当地时刻",
                                        "minLength": 1,
                                        "maxLength": 5,
                                        "pattern": "^(?:[01]\\d|2[0-3]):[0-5]\\d$",
                                    },
                                    "state": {
                                        "type": "string",
                                        "description": "状态",
                                        "enum": [
                                            "planned",
                                            "candidate",
                                            "booked",
                                            "done",
                                            "cancelled",
                                            "locked",
                                        ],
                                    },
                                    "sources": {
                                        "type": "array",
                                        "description": "已关联的依据编号",
                                        "minItems": 0,
                                        "maxItems": 20,
                                        "items": {
                                            "type": "string",
                                            "description": "来源编号",
                                            "minLength": 1,
                                            "maxLength": 48,
                                            "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                        },
                                    },
                                },
                                "required": [
                                    "id",
                                    "place",
                                    "date",
                                    "time",
                                    "state",
                                    "sources",
                                ],
                                "additionalProperties": False,
                            },
                        },
                        "proposed": {
                            "type": "array",
                            "description": "完整新计划",
                            "minItems": 0,
                            "maxItems": 48,
                            "items": {
                                "type": "object",
                                "description": "带原始来源的事项",
                                "properties": {
                                    "id": {
                                        "type": "string",
                                        "description": "事项编号",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "place": {
                                        "type": "string",
                                        "description": "地点或会议名称",
                                        "minLength": 1,
                                        "maxLength": 80,
                                        "pattern": "\\S",
                                    },
                                    "date": {
                                        "type": "string",
                                        "description": "当地日期",
                                        "minLength": 1,
                                        "maxLength": 10,
                                        "pattern": "^\\d{4}-\\d\\d-\\d\\d$",
                                    },
                                    "time": {
                                        "type": "string",
                                        "description": "当地时刻",
                                        "minLength": 1,
                                        "maxLength": 5,
                                        "pattern": "^(?:[01]\\d|2[0-3]):[0-5]\\d$",
                                    },
                                    "state": {
                                        "type": "string",
                                        "description": "状态",
                                        "enum": [
                                            "planned",
                                            "candidate",
                                            "booked",
                                            "done",
                                            "cancelled",
                                            "locked",
                                        ],
                                    },
                                    "sources": {
                                        "type": "array",
                                        "description": "已关联的依据编号",
                                        "minItems": 0,
                                        "maxItems": 20,
                                        "items": {
                                            "type": "string",
                                            "description": "来源编号",
                                            "minLength": 1,
                                            "maxLength": 48,
                                            "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                        },
                                    },
                                },
                                "required": [
                                    "id",
                                    "place",
                                    "date",
                                    "time",
                                    "state",
                                    "sources",
                                ],
                                "additionalProperties": False,
                            },
                        },
                        "version": {
                            "type": "integer",
                            "description": "当前版本",
                            "minimum": 0,
                            "maximum": 1000000000,
                        },
                        "base_version": {
                            "type": "integer",
                            "description": "拟稿依据的版本",
                            "minimum": 0,
                            "maximum": 1000000000,
                        },
                        "booked_sources": {
                            "type": "array",
                            "description": "已确认有效的预约来源编号",
                            "minItems": 0,
                            "maxItems": 96,
                            "items": {
                                "type": "string",
                                "description": "来源编号",
                                "minLength": 1,
                                "maxLength": 48,
                                "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                            },
                        },
                        "request": {
                            "type": "object",
                            "description": "用户明确选定的一项操作",
                            "properties": {
                                "target": {
                                    "type": "string",
                                    "description": "目标编号",
                                    "minLength": 1,
                                    "maxLength": 48,
                                    "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                },
                                "action": {
                                    "type": "string",
                                    "description": "操作",
                                    "enum": ["move", "remove"],
                                },
                                "time": {
                                    "type": "string",
                                    "description": "仅改时必填",
                                    "minLength": 1,
                                    "maxLength": 5,
                                    "pattern": "^(?:[01]\\d|2[0-3]):[0-5]\\d$",
                                },
                            },
                            "required": ["target", "action"],
                            "additionalProperties": False,
                        },
                    },
                    "required": [
                        "current",
                        "proposed",
                        "version",
                        "base_version",
                        "booked_sources",
                        "request",
                    ],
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
