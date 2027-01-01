from test_api import create, join, action, read, A, B


def test_invitation_preview_minimal_and_revocable(client):
    trip = create(client)
    r = client.get("/api/invitations/" + trip["invite"])
    assert r.status_code == 200
    assert set(r.json()) == {"name", "destination", "start", "end", "member_count"}
    assert r.json()["member_count"] == 1
    action(client, trip, "invite", active=False)
    assert client.get("/api/invitations/" + trip["invite"]).status_code == 404


def test_reply_is_explicit_owner_only_and_survives_publish(client):
    trip = create(client)
    join(client, trip)
    action(client, trip, "request", who=B, text="想去北海")
    trip = read(client, trip)
    qid = trip["requests"][0]["id"]
    action(
        client,
        trip,
        "respond",
        who=B,
        code=403,
        id=qid,
        status="已纳入",
        explanation="伪造回复",
    )
    action(client, trip, "respond", code=422, id=qid, status="暂不安排", explanation="")
    action(
        client,
        trip,
        "respond",
        id=qid,
        status="待讨论",
        explanation="先保留预约，晚饭时商量",
    )
    action(client, trip, "request", who=B, text="还有另一条建议")
    action(client, trip, "material", place="北海", confirmed=True)
    action(client, trip, "generate", mode="mock")
    trip = read(client, trip)
    action(client, trip, "publish", draft_id=trip["draft"]["id"], accept=True)
    requests = read(client, trip, B)["requests"]
    assert requests[0]["status"] == "待讨论"
    assert requests[0]["explanation"] == "先保留预约，晚饭时商量"
    assert requests[0]["responded_by"] == "小林"
    assert requests[1]["status"] == "待处理"
    assert "responded_by" not in requests[1]
