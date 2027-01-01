"""同路书 · 多人确认状态复核。独立只读工具。"""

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


from datetime import datetime


def run(data: dict) -> dict:
    """Summarize trusted receipts for a single draft without answering for anyone."""
    slots, answers = data["questions"], data["receipts"]
    unique([q["id"] for q in slots], "问题编号")
    unique([q["member"] for q in slots], "成员编号")
    parse = datetime.fromisoformat
    start, end, now = map(parse, (data["issued"], data["expires"], data["as_of"]))
    ensure(start < end and start <= now, "发出、截止或统计时刻不合理")
    for item in [data, *answers]:
        ensure(type(item["version"]) is int, "版本应为整数")
    owners = {q["id"]: q["member"] for q in slots}
    counts = {}
    for a in answers:
        k = a["question"]
        counts[k] = counts.get(k, 0) + 1
    errors, decisions = [], {}
    for n, a in enumerate(answers):
        q = a["question"]
        t = parse(a["at"])
        reason = None
        if q not in owners:
            reason = "unknown_question"
        elif any(a[k] != data[k] for k in ("draft", "run", "version")):
            reason = "wrong_revision"
        elif a["actor"] != owners[q]:
            reason = "wrong_member"
        elif not start <= t < end or t > now:
            reason = "invalid_time"
        elif counts[q] > 1:
            reason = "duplicate"
        if reason:
            errors.append({"index": n, "reason": reason})
        else:
            decisions[q] = a["decision"]
    groups = {"accept": [], "reject": [], "expired": [], "waiting": []}
    if not data["stale"]:
        for q, m in owners.items():
            state = decisions.get(q, "expired" if now >= end else "waiting")
            groups[state].append(m)
    if data["stale"]:
        result = "stale"
    elif errors:
        result = "invalid"
    elif groups["reject"]:
        result = "rejected"
    elif groups["expired"]:
        result = "expired"
    elif groups["waiting"]:
        result = "waiting"
    else:
        result = "all_accepted"
    return dict(status=result, groups=groups, errors=errors, published=False)


class TlsCheckReceiptsTool(Tool):
    """核对每人一次的答复记录，按问题、成员、草稿、批次、版本和截止时间检查，列出未回复者和异常记录。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="tls_check_receipts",
                name="tls_check_receipts",
                description="核对每人一次的答复记录，按问题、成员、草稿、批次、版本和截止时间检查，列出未回复者和异常记录。",
                input_params={
                    "type": "object",
                    "description": "单版草稿的确认记录",
                    "properties": {
                        "draft": {
                            "type": "string",
                            "description": "草稿编号",
                            "minLength": 1,
                            "maxLength": 48,
                            "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                        },
                        "run": {
                            "type": "string",
                            "description": "生成批次",
                            "minLength": 1,
                            "maxLength": 48,
                            "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                        },
                        "version": {
                            "type": "integer",
                            "description": "计划版本",
                            "minimum": 0,
                            "maximum": 1000000000,
                        },
                        "stale": {
                            "type": "boolean",
                            "description": "该轮草稿是否已失效",
                        },
                        "issued": {
                            "type": "string",
                            "description": "发出时间",
                            "minLength": 1,
                            "maxLength": 25,
                            "pattern": "^\\d{4}-\\d\\d-\\d\\dT(?:[01]\\d|2[0-3]):[0-5]\\d(?::00)?(?:Z|[+-](?:(?:0\\d|1[0-3]):[0-5]\\d|14:00))$",
                        },
                        "expires": {
                            "type": "string",
                            "description": "共同截止时刻，不含该分钟",
                            "minLength": 1,
                            "maxLength": 25,
                            "pattern": "^\\d{4}-\\d\\d-\\d\\dT(?:[01]\\d|2[0-3]):[0-5]\\d(?::00)?(?:Z|[+-](?:(?:0\\d|1[0-3]):[0-5]\\d|14:00))$",
                        },
                        "as_of": {
                            "type": "string",
                            "description": "本次统计时刻",
                            "minLength": 1,
                            "maxLength": 25,
                            "pattern": "^\\d{4}-\\d\\d-\\d\\dT(?:[01]\\d|2[0-3]):[0-5]\\d(?::00)?(?:Z|[+-](?:(?:0\\d|1[0-3]):[0-5]\\d|14:00))$",
                        },
                        "questions": {
                            "type": "array",
                            "description": "本轮应答清单",
                            "minItems": 1,
                            "maxItems": 80,
                            "items": {
                                "type": "object",
                                "description": "一人一个问题",
                                "properties": {
                                    "id": {
                                        "type": "string",
                                        "description": "问题编号",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "member": {
                                        "type": "string",
                                        "description": "指定成员",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                },
                                "required": ["id", "member"],
                                "additionalProperties": False,
                            },
                        },
                        "receipts": {
                            "type": "array",
                            "description": "完整回复列表，按接收顺序",
                            "minItems": 0,
                            "maxItems": 160,
                            "items": {
                                "type": "object",
                                "description": "经宿主核验过身份的回复",
                                "properties": {
                                    "draft": {
                                        "type": "string",
                                        "description": "草稿编号",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "run": {
                                        "type": "string",
                                        "description": "生成批次",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "version": {
                                        "type": "integer",
                                        "description": "计划版本",
                                        "minimum": 0,
                                        "maximum": 1000000000,
                                    },
                                    "question": {
                                        "type": "string",
                                        "description": "问题编号",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "actor": {
                                        "type": "string",
                                        "description": "实际回复成员",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "at": {
                                        "type": "string",
                                        "description": "回复时刻",
                                        "minLength": 1,
                                        "maxLength": 25,
                                        "pattern": "^\\d{4}-\\d\\d-\\d\\dT(?:[01]\\d|2[0-3]):[0-5]\\d(?::00)?(?:Z|[+-](?:(?:0\\d|1[0-3]):[0-5]\\d|14:00))$",
                                    },
                                    "decision": {
                                        "type": "string",
                                        "description": "选择",
                                        "enum": ["accept", "reject"],
                                    },
                                },
                                "required": [
                                    "draft",
                                    "run",
                                    "version",
                                    "question",
                                    "actor",
                                    "at",
                                    "decision",
                                ],
                                "additionalProperties": False,
                            },
                        },
                    },
                    "required": [
                        "draft",
                        "run",
                        "version",
                        "stale",
                        "issued",
                        "expires",
                        "as_of",
                        "questions",
                        "receipts",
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
