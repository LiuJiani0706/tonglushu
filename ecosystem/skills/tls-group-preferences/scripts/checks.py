"""Exercise the CLI in a clean Python interpreter, without installing packages."""

import json
from pathlib import Path
import subprocess
import sys

folder = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads(
        (folder / "examples" / (name + ".json")).read_text(encoding="utf-8")
    )


def call(x):
    return subprocess.run(
        [sys.executable, "-I", "-S", str(folder / "scripts" / "assess.py")],
        input=(x if isinstance(x, str) else json.dumps(x)).encode("utf-8"),
        capture_output=True,
        timeout=10,
    )


passed = []


def check(title, x, predicate=None):
    p = call(x)
    if predicate is None:
        assert (
            p.returncode == 2 and "error" in json.loads(p.stderr) and not p.stdout
        ), title
    else:
        assert p.returncode == 0, (title, p.stderr)
        out = json.loads(p.stdout)
        assert predicate(out) and out["published"] is False, (title, out)
    passed.append(title)
    print("PASS", title)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    x = read("trip")
    y = read("meeting")
    a, b = x["members"]

    def pair(p, q):
        return dict(
            x, members=[dict(a, preferences=p), dict(b, preferences=q)], items=[]
        )

    def categories(out):
        return {r["category"] for r in out["findings"]}

    check(
        "时间与偏好分歧",
        x,
        lambda o: categories(o)
        == {"体力限制冲突", "最早出发冲突", "兴趣冲突", "饮食分歧", "预算分歧"}
        and o["ask_individually"] == ["A"],
    )
    check(
        "已关联愿望也不算同意",
        x,
        lambda o: any(
            r["item_ids"] == ["stop1"] and r["status"] == "待讨论"
            for r in o["requirements"]
        ),
    )
    check(
        "会议日程缺失时间",
        y,
        lambda o: o["missing"] == [dict(item="panel", field="time")]
        and o["ask_individually"] == ["M"],
    )
    check(
        "已取消事项不计入站数",
        dict(x, items=[dict(r, cancelled=True) for r in x["items"]]),
        lambda o: not o["ask_individually"]
        and all(not r["item_ids"] for r in o["requirements"]),
    )
    check(
        "日均和全队总额等价",
        pair(
            dict(budget="200", budget_scope="个人日均"),
            dict(budget="800", budget_scope="全队总额"),
        ),
        lambda o: not o["findings"],
    )
    check(
        "预算口径未知",
        pair(
            dict(budget="200", budget_scope="不确定"),
            dict(budget="10", budget_scope="个人总额"),
        ),
        lambda o: not o["findings"]
        and o["missing"] == [dict(member="A", field="budget_scope")],
    )
    check(
        "仅精确饮食标签匹配",
        pair(dict(diet="不吃素食"), dict(diet="烤鸭")),
        lambda o: not o["findings"],
    )
    check(
        "无偏好不默认同意",
        pair({}, {}),
        lambda o: not o["findings"] and not o["requirements"],
    )
    check("重复成员", dict(x, members=[a, a]))
    check("错误日序号", dict(x, items=[dict(x["items"][0], day=3)]))
    check("非法日期", dict(x, start="2027-02-29"))
    check("错误时间", pair(dict(earliest_start="26:00"), {}))
    check("负预算", pair(dict(budget="-1", budget_scope="个人总额"), {}))
    check("预算不能擅自按人均计算", pair(dict(budget="100"), {}))
    check("站数误填布尔值", pair(dict(max_stops=True), {}))
    check("重复 JSON 键", '{"start":1,"start":2}')
    check("多余身份字段", dict(x, phone="example"))
    print("PASSED", len(passed))
