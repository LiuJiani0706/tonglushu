"""A planner may only edit selected, unlocked rows in a published itinerary."""

from copy import deepcopy
import pytest
from fastapi import HTTPException
from test_api import create, action, generate, read


def initial(c):
    t = create(c)
    for i, name in enumerate(["甲馆", "乙园", "丙园"]):
        action(
            c,
            t,
            "material",
            place=name,
            date=t["start"],
            confirmed=True,
            booked=i == 0,
            time=f"{9+i*3:02}:00",
        )
    d = generate(c, t)["draft"]
    action(c, t, "publish", draft_id=d["id"], accept=True)
    return read(c, t)


@pytest.mark.parametrize("target", [1, 2])
@pytest.mark.parametrize("clock", ["", "14:10", "17:00", "16:05", "18:00"])
def test_scoped_revision_preserves_every_other_field(client, target, clock):
    from backend.proposals import apply_proposal

    t = initial(client)
    items = t["published"]["items"]
    before = deepcopy(items)
    updated = apply_proposal(
        items,
        dict(
            reason="建议调整",
            changes=[
                dict(index=target + 1, action="move" if clock else "remove", time=clock)
            ],
        ),
        t,
        items[target]["id"],
    )
    if clock:
        before[target]["time"] = clock
    else:
        del before[target]
    assert updated["items"] == before and items == read(client, t)["published"]["items"]


@pytest.mark.parametrize("indices", [[1], [2], [4], [3, 3], [2, 3]])
def test_wrong_target_booking_and_duplicate_refused(client, indices):
    from backend.proposals import apply_proposal

    t = initial(client)
    items = t["published"]["items"]
    with pytest.raises(HTTPException):
        apply_proposal(
            items,
            dict(
                reason="取消",
                changes=[dict(index=i, action="remove", time="") for i in indices],
            ),
            t,
            items[2]["id"],
        )


def test_invalid_scope_is_never_silently_ignored(client):
    t = initial(client)
    action(client, t, "generate", mode="real", target_item_id="missing", code=422)
    action(
        client,
        t,
        "generate",
        mode="mock",
        target_item_id=t["published"]["items"][1]["id"],
        code=422,
    )
    assert len(read(client, t)["runs"]) == 1


def test_sunset_request_leaves_schedule_unchanged_in_rule_demo(client):
    t = initial(client)
    s = generate(client, t, text="看晚霞要多少钱")
    assert s["draft"]["items"] == t["published"]["items"]


def test_candidate_does_not_return_after_removal(client):
    t = initial(client)
    d = generate(client, t, text="少去一站")["draft"]
    action(client, t, "publish", draft_id=d["id"], accept=True)
    assert generate(client, t)["draft"]["items"] == d["items"]


def test_incomplete_undated_booking_cannot_gain_time(client):
    from backend.proposals import apply_proposal

    t = create(client)
    action(client, t, "material", place="车站", booked=True, confirmed=True)
    t = generate(client, t)
    with pytest.raises(HTTPException):
        apply_proposal(
            t["draft"]["items"],
            dict(reason="测试", changes=[dict(index=1, action="move", time="14:00")]),
            t,
            "",
        )


def test_scoped_run_does_not_inject_new_wishes_or_materials(client):
    from backend.proposals import candidates_for_trip
    from test_workspace import pref

    t = initial(client)
    action(client, t, "material", place="新一站", confirmed=True)
    action(client, t, "preferences", preferences=pref("新愿望"))
    s = read(client, t)
    assert len(candidates_for_trip(s)) == 5
    assert (
        candidates_for_trip(s, scope=s["published"]["items"][1]["id"])
        == s["published"]["items"]
    )


def test_revocation_does_not_hide_risk_or_change_historical_booking(client):
    t = initial(client)
    action(client, t, "delete_material", id=t["materials"][0]["id"])
    s = generate(client, t)
    assert s["draft"]["items"][0] == t["published"]["items"][0]
    assert any(f["category"] == "预约来源已撤销" for f in s["draft"]["findings"])


def test_scoped_run_rejects_stale_selector_and_missing_keys(client):
    from backend.proposals import apply_proposal

    t = initial(client)
    d = generate(client, t)["draft"]
    action(client, t, "edit", draft_id=d["id"], code=422)
    from backend.proposals import candidates_for_trip

    with pytest.raises(HTTPException):
        candidates_for_trip(t, scope="removed")


def test_relative_delay_is_calculated_and_checked_not_guessed(client):
    from backend.proposals import apply_adjustment

    t = initial(client)
    items = t["published"]["items"]
    target = items[1]["id"]
    cmd = dict(action="delay", minutes=35)
    d = apply_adjustment(items, cmd, t, target, "延误35分钟")
    assert d["items"][1]["time"] == "12:35" and items[1]["time"] == "12:00"
    assert d["items"][0] == items[0] and d["items"][2] == items[2]
    with pytest.raises(HTTPException):
        apply_adjustment(items, cmd, t, target, "延误30分钟")
    with pytest.raises(HTTPException):
        apply_adjustment(
            items, dict(action="delay", minutes=800), t, target, "晚点800分钟"
        )
    with pytest.raises(HTTPException):
        apply_adjustment(
            items, dict(action="remove", minutes=0), t, target, "延迟30分钟"
        )


def test_scoped_removal_and_cross_day_refusal(client):
    from backend.proposals import apply_adjustment

    t = initial(client)
    items = t["published"]["items"]
    d = apply_adjustment(
        items, dict(action="remove", minutes=0), t, items[1]["id"], "取消第二站"
    )
    assert d["items"] == items[:1] + items[2:]
    with pytest.raises(HTTPException):
        apply_adjustment(
            items, dict(action="delay", minutes=50), t, items[1]["id"], "取消第二站"
        )
