import asyncio
from backend.workflow import run_workflow


def test_sdk_graph():
    t = dict(
        id="test",
        destination="北京",
        start="2026-12-01",
        end="2026-12-03",
        version=0,
        members=[
            dict(
                id="a",
                name="甲",
                active=True,
                preferences={"wish": "故宫", "pace": "轻松"},
            )
        ],
        materials=[],
        requests=[],
        published=None,
    )
    stages = []
    p = asyncio.run(
        run_workflow(
            t, {"mode": "mock", "request": "", "member_id": "a"}, stages.append
        )
    )
    assert p["items"][0]["place"] == "故宫"
    assert len(stages) == 3


def test_rule_review_sources_and_uncertainty():
    from backend.domain import review

    items = [
        dict(id="a", place="A 分店", time="16:30", source_ids=["s"]),
        dict(id="b", place="B 分店", time="", source_ids=[]),
    ]
    sources = [
        dict(id="s", place="A 分店", cutoff="16:00", source="确认来源", confirmed=True)
    ]
    result = review(items, sources, [dict(name="甲", preferences=None)])
    assert any(f["item_id"] == "a" and "确认来源" in f["evidence"] for f in result)
    assert not any(
        f["item_id"] == "b" and f["category"] == "停止入场冲突" for f in result
    )
    assert any(f["category"] == "交通时间未知" for f in result)


def test_model_output_requires_confirmed_facts():
    import pytest
    from fastapi import HTTPException
    from backend.domain import protect_plan
    from backend.models import Plan

    t = dict(start="", end="", materials=[], published=None, members=[dict(id="a")])
    p = Plan.model_validate(
        dict(
            items=[dict(id="x", day=1, place="未知地点", lat=40, lng=116)],
            explanation="测试",
        )
    ).model_dump()
    with pytest.raises(HTTPException):
        protect_plan(p, t, strict=True)
    p["items"][0].update(lat=None, lng=None, status="已预订")
    with pytest.raises(HTTPException):
        protect_plan(p, t, strict=True)
