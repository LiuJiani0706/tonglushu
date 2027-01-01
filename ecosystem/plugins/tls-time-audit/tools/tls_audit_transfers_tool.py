"""同路书 · 活动与交通衔接。独立只读工具。"""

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


from datetime import datetime, timezone


def run(data: dict) -> dict:
    """Audit ordered stops and known transfers; a missing transfer is unknown."""
    rows = data["events"]
    unique([r["id"] for r in rows], "日程编号")
    times = [datetime.fromisoformat(r["start"]).astimezone(timezone.utc) for r in rows]
    ensure(times == sorted(times), "请按实际开始时间的先后顺序传入事项")
    ensure("from_previous" not in rows[0], "第一项不能填写上一段交通")
    conflicts = []
    unknown = []
    for j in range(1, len(rows)):
        for i in range(j):
            a, b = rows[i], rows[j]
            gap = int((times[j] - times[i]).total_seconds() // 60)
            pair = {"from": a["id"], "to": b["id"]}
            duration = a.get("stay")
            if duration is not None and duration > gap:
                conflicts.append(dict(pair, reason="overlap", shortfall=duration - gap))
            if j != i + 1:
                continue
            travel = b.get("from_previous")
            if duration is None or travel is None:
                unknown.append(dict(pair, reason="missing_stay_or_transfer"))
            minimum = (duration or 0) + (travel or 0)
            if (travel or 0) > 0 and minimum > gap:
                conflicts.append(dict(pair, reason="transfer", shortfall=minimum - gap))
    return dict(
        verdict="conflict" if conflicts else "unknown" if unknown else "ok",
        conflicts=conflicts,
        unknown=unknown,
        conflict_count=len(conflicts),
    )


class TlsAuditTransfersTool(Tool):
    """按开始时间顺序核查活动重叠、相邻交通余量及缺失信息。返回每对事项的已知最小缺口，重叠与交通缺口不能累加。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="tls_audit_transfers",
                name="tls_audit_transfers",
                description="按开始时间顺序核查活动重叠、相邻交通余量及缺失信息。返回每对事项的已知最小缺口，重叠与交通缺口不能累加。",
                input_params={
                    "type": "object",
                    "description": "有序安排",
                    "properties": {
                        "events": {
                            "type": "array",
                            "description": "按开始时间升序，含时区",
                            "minItems": 2,
                            "maxItems": 32,
                            "items": {
                                "type": "object",
                                "description": "有序事项",
                                "properties": {
                                    "id": {
                                        "type": "string",
                                        "description": "事项编号",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "start": {
                                        "type": "string",
                                        "description": "含时区的开始时刻",
                                        "minLength": 1,
                                        "maxLength": 25,
                                        "pattern": "^\\d{4}-\\d\\d-\\d\\dT(?:[01]\\d|2[0-3]):[0-5]\\d(?::00)?(?:Z|[+-](?:(?:0\\d|1[0-3]):[0-5]\\d|14:00))$",
                                    },
                                    "stay": {
                                        "type": "integer",
                                        "description": "停留分钟数",
                                        "minimum": 1,
                                        "maximum": 2880,
                                    },
                                    "from_previous": {
                                        "type": "integer",
                                        "description": "从上一站抵达所需分钟。仅确认不需移动时可填零",
                                        "minimum": 0,
                                        "maximum": 1440,
                                    },
                                },
                                "required": ["id", "start"],
                                "additionalProperties": False,
                            },
                        }
                    },
                    "required": ["events"],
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
