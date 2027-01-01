"""同路书 · 到场截止核查。独立只读工具。"""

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


"""Portable, read-only deadline check. Python 3.11+, standard library only."""

from datetime import datetime, date, timezone, timedelta
import re


def _instant(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::00)?(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ValueError("Provide a minute-precision ISO timestamp with UTC offset")
    return datetime.fromisoformat(value)


def check_window(arrival, evidence, buffer_minutes, booking_date=None):
    """Emit evidence IDs and both margins. Do not select among conflicting sources."""
    if type(buffer_minutes) is not int or buffer_minutes < 0:
        raise ValueError("buffer_minutes must be a nonnegative integer")
    result = dict(
        verdict="unknown",
        rule_code="no_evidence",
        evidence_ids=[],
        margin_minutes=None,
        safe_margin_minutes=None,
        latest_safe_arrival=None,
    )
    if not arrival:
        return dict(result, rule_code="missing_arrival")
    actual = _instant(arrival)
    deadlines = []
    for record in evidence:
        if (
            record.get("valid") is not True
            or not record.get("id")
            or not record.get("cutoff")
        ):
            continue
        result["evidence_ids"].append(record["id"])
        deadlines.append(_instant(record["cutoff"]))
    if not deadlines:
        return result
    if len(set(deadlines)) != 1 or len({d.utcoffset() for d in deadlines}) != 1:
        return dict(result, rule_code="disagreement")
    deadline = deadlines[0]
    if booking_date and (
        actual.astimezone(deadline.tzinfo).date() != date.fromisoformat(booking_date)
        or deadline.date() != date.fromisoformat(booking_date)
    ):
        return dict(result, verdict="conflict", rule_code="wrong_date")
    margin = int(
        (
            deadline.astimezone(timezone.utc) - actual.astimezone(timezone.utc)
        ).total_seconds()
        // 60
    )
    remaining = margin - buffer_minutes
    safe = deadline - timedelta(minutes=buffer_minutes)
    return dict(
        result,
        verdict="ok" if remaining >= 0 else "conflict",
        rule_code=(
            "within_window" if remaining >= 0 else "late" if margin < 0 else "buffer"
        ),
        latest_safe_arrival=safe.isoformat(timespec="minutes"),
        margin_minutes=margin,
        safe_margin_minutes=remaining,
    )


def run(data: dict) -> dict:
    """Compare local dates in the timezone of the deadline."""
    unique([s["id"] for s in data["evidence"]], "依据编号")
    data.setdefault("arrival", None)
    return check_window(**data)


class TlsCheckArrivalTool(Tool):
    """有明确截止依据时检查错日、缓冲不足、来源分歧及最晚可到时间。缺少到达时刻或可信依据时保留未知。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="tls_check_arrival",
                name="tls_check_arrival",
                description="有明确截止依据时检查错日、缓冲不足、来源分歧及最晚可到时间。缺少到达时刻或可信依据时保留未知。",
                input_params={
                    "type": "object",
                    "description": "到场核验",
                    "properties": {
                        "arrival": {
                            "type": "string",
                            "description": "计划抵达，使用 ISO 8601，含偏移",
                            "minLength": 1,
                            "maxLength": 25,
                            "pattern": "^\\d{4}-\\d\\d-\\d\\dT(?:[01]\\d|2[0-3]):[0-5]\\d(?::00)?(?:Z|[+-](?:(?:0\\d|1[0-3]):[0-5]\\d|14:00))$",
                        },
                        "evidence": {
                            "type": "array",
                            "description": "互相独立的依据",
                            "minItems": 0,
                            "maxItems": 20,
                            "items": {
                                "type": "object",
                                "description": "截止依据",
                                "properties": {
                                    "id": {
                                        "type": "string",
                                        "description": "来源编号",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "valid": {
                                        "type": "boolean",
                                        "description": "该条是否有效",
                                    },
                                    "cutoff": {
                                        "type": "string",
                                        "description": "含偏移的截止时刻",
                                        "minLength": 1,
                                        "maxLength": 25,
                                        "pattern": "^\\d{4}-\\d\\d-\\d\\dT(?:[01]\\d|2[0-3]):[0-5]\\d(?::00)?(?:Z|[+-](?:(?:0\\d|1[0-3]):[0-5]\\d|14:00))$",
                                    },
                                },
                                "required": ["id", "valid", "cutoff"],
                                "additionalProperties": False,
                            },
                        },
                        "buffer_minutes": {
                            "type": "integer",
                            "description": "需要预留的分钟数",
                            "minimum": 0,
                            "maximum": 1440,
                        },
                        "booking_date": {
                            "type": "string",
                            "description": "截止地预约日，可省略",
                            "minLength": 1,
                            "maxLength": 10,
                            "pattern": "^\\d{4}-\\d\\d-\\d\\d$",
                        },
                    },
                    "required": ["evidence", "buffer_minutes"],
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
