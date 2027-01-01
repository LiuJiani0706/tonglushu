"""同路书 · 有向站间排序。独立只读工具。"""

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


from itertools import permutations


def choose(table: dict, a: str, b: str, opt: dict):
    """Apply the product's transport thresholds to one directed pair."""

    def lookup(profile):
        return table.get((a, b, profile))

    mode = opt["mode"]
    if mode == "auto":
        foot = lookup("foot")
        if foot and foot["meters"] <= (500 if opt["low_walk"] else 1500):
            return foot
        ride = lookup("car")
        if ride:
            return ride
        if foot and foot["meters"] <= 3000 and not opt["low_walk"]:
            return foot
    else:
        value = lookup(mode)
        if value:
            return value
    return None


def run(data: dict) -> dict:
    """Compare complete directed paths among permutations of one day's stops."""
    stops = data["stops"]
    unique(stops, "站点")
    locked = data.get("pinned", [])
    unique(locked, "固定站")
    ensure(set(locked) <= set(stops), "固定站须在原路线内")
    first = data.get("first")
    last = data.get("last")
    ensure(all(x in stops for x in [first, last] if x is not None), "首末站须在列表内")
    ensure(not first or first != last, "首末站不能相同")
    table = {}
    for v in data["edges"]:
        a, b = v["origin"], v["destination"]
        ensure(a in stops and b in stops and a != b, "路段起止点无效")
        k = a, b, v["mode"]
        ensure(k not in table, "同方向同方式的路段冲突，请先核对")
        table[k] = v
    opt = dict(mode=data["mode"], low_walk=data.get("low_walk", False))
    graph = {(a, b): choose(table, a, b, opt) for a, b in permutations(stops, 2)}
    best = None
    valid = 0
    compared = 0
    for order in permutations(stops):
        if (first and order[0] != first) or (last and order[-1] != last):
            continue
        if any(s in locked and order[i] != s for i, s in enumerate(stops)):
            continue
        valid += 1
        legs = [graph[pair] for pair in zip(order, order[1:])]
        if None in legs:
            continue
        compared += 1
        meters = sum(v["meters"] for v in legs)
        travel = sum(v["minutes"] for v in legs)
        penalty = (
            8 * sum(v["mode"] == "car" for v in legs) if opt["mode"] == "auto" else 0
        )
        cost = (
            (meters, travel + penalty)
            if data["priority"] == "distance"
            else (travel + penalty, meters)
        )
        if best is None or cost < best[0]:
            best = (
                cost,
                dict(
                    order=list(order),
                    meters=meters,
                    minutes=travel,
                    ranking_penalty_minutes=penalty,
                    legs=legs,
                ),
            )
    result = dict(
        eligible_orders=valid,
        compared_orders=compared,
        missing_pairs=[list(k) for k, v in graph.items() if not v],
    )
    if not valid:
        return dict(result, status="constraint_conflict", order=None)
    if not best:
        return dict(result, status="unknown", order=None, minutes=None, meters=None)
    return dict(
        result, **best[1], status="complete" if valid == compared else "partial"
    )


class TlsOrderStopsTool(Tool):
    """输入单日 2 至 7 站与有方向的路程表，按给定位置限制和出行方式比较距离或耗时。资料不全时标明已比较的范围。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="tls_order_stops",
                name="tls_order_stops",
                description="输入单日 2 至 7 站与有方向的路程表，按给定位置限制和出行方式比较距离或耗时。资料不全时标明已比较的范围。",
                input_params={
                    "type": "object",
                    "description": "单日路径比较",
                    "properties": {
                        "stops": {
                            "type": "array",
                            "description": "给出原始顺序",
                            "minItems": 2,
                            "maxItems": 7,
                            "items": {
                                "type": "string",
                                "description": "站点编号",
                                "minLength": 1,
                                "maxLength": 48,
                                "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                            },
                        },
                        "edges": {
                            "type": "array",
                            "description": "只提供已知路段，方向不同须分列",
                            "minItems": 0,
                            "maxItems": 84,
                            "items": {
                                "type": "object",
                                "description": "单条有向记录",
                                "properties": {
                                    "origin": {
                                        "type": "string",
                                        "description": "起点",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "destination": {
                                        "type": "string",
                                        "description": "终点",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "mode": {
                                        "type": "string",
                                        "description": "交通方式",
                                        "enum": ["foot", "car"],
                                    },
                                    "minutes": {
                                        "type": "integer",
                                        "description": "向上取整后的预计分钟",
                                        "minimum": 1,
                                        "maximum": 1440,
                                    },
                                    "meters": {
                                        "type": "integer",
                                        "description": "路网米数",
                                        "minimum": 1,
                                        "maximum": 5000000,
                                    },
                                },
                                "required": [
                                    "origin",
                                    "destination",
                                    "mode",
                                    "minutes",
                                    "meters",
                                ],
                                "additionalProperties": False,
                            },
                        },
                        "first": {
                            "type": "string",
                            "description": "强制首站",
                            "minLength": 1,
                            "maxLength": 48,
                            "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                        },
                        "last": {
                            "type": "string",
                            "description": "强制末站",
                            "minLength": 1,
                            "maxLength": 48,
                            "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                        },
                        "pinned": {
                            "type": "array",
                            "description": "固定在原序号的站点",
                            "minItems": 0,
                            "maxItems": 7,
                            "items": {
                                "type": "string",
                                "description": "站点编号",
                                "minLength": 1,
                                "maxLength": 48,
                                "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                            },
                        },
                        "mode": {
                            "type": "string",
                            "description": "指定交通方式，或按路段规则自动选择",
                            "enum": ["foot", "car", "auto"],
                        },
                        "low_walk": {
                            "type": "boolean",
                            "description": "自动模式下减少步行",
                        },
                        "priority": {
                            "type": "string",
                            "description": "排序目标",
                            "enum": ["time", "distance"],
                        },
                    },
                    "required": ["stops", "edges", "mode", "priority"],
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
