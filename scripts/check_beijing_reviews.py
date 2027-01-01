"""Import isolated review fixtures, never edit an organizer's real decisions."""

from pathlib import Path
import tempfile
from time import sleep, monotonic
import argparse
import csv
import json
from check_platform_http import create, read, serve, action
from backend.beijing_catalog import COLUMNS, MULTI, PREVIEW


def fixture(path, columns, removed=""):
    # Synthetic decisions on the local candidate snapshot, not an actual approval.
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for row in json.loads(PREVIEW.read_text())["places"]:
            key = row["id"]
            decision = (
                "通过"
                if key in {"P03", "P05", "P06", "P07", "P10", "F01", "P09"}
                else "待审核"
            )
            if key == removed:
                decision = "不收录"
            r = dict(
                编号=key,
                名称=row["place"],
                片区=row["area"],
                估算时长=row["estimate"],
                待核实=row["check"],
                出处=" | ".join(row["sources"]),
                审核=decision,
                意见="合成测试，禁止当成真实审核",
            )
            if columns == MULTI:
                r.update(
                    编号="BJ-" + key,
                    城市="北京",
                    类别="特色餐饮" if key[0] == "F" else "景点与街区",
                    来源读取情况=" | ".join(
                        "摘要" if a else "正文" for a in row["summary_only"]
                    ),
                )
            writer.writerow(r)
        if columns == MULTI:
            writer.writerow(
                dict(
                    编号="SH-P01",
                    城市="上海",
                    名称="外地样例",
                    类别="景点与街区",
                    审核="通过",
                )
            )
            writer.writerow(
                dict(
                    编号="BJ-R01",
                    城市="北京",
                    名称="组合路线",
                    类别="组合路线",
                    审核="通过",
                )
            )
        else:
            writer.writerow(dict(编号="R01", 名称="组合路线", 审核="通过"))


def suggest(c, t, log, count):
    info = c.get("/api/health").json()["beijing_catalog"]
    assert info["status"] == "通过" and info["count"] == count
    rid = action(
        c,
        t,
        "generate",
        mode="real",
        strategy="beijing",
        catalog_revision=info["revision"],
        text="想逛老街、在湖边走走，喜欢历史",
    )["run_id"]
    start = monotonic()
    while monotonic() - start < 250:
        state = read(c, t)
        r = state["runs"][-1]
        if r["status"] != "running":
            break
        sleep(0.2)
    assert r["id"] == rid and r["status"] == "succeeded", (r.get("error"), rid)
    d = state["draft"]
    assert r["mode"] == "real" and r["planner"] == "jiuwenswarm"
    assert all(
        v["status"] == "通过" and v["revision"] == info["revision"]
        for v in d["ideas"].values()
    )
    codes = [v["code"] for v in d["ideas"].values()]
    assert codes and set(codes) <= {"P03", "P05", "P06", "P07", "P10", "F01", "P09"}
    assert {
        "jiuwenswarm",
        "auditor",
        "planner",
        "inspect_schedule",
        "beijing_catalog",
    } <= {x["step"] for x in r["trace"] if x["status"] == "succeeded"}
    log(
        "request",
        info=info,
        run=rid,
        planner=r["planner"],
        mode=r["mode"],
        codes=codes,
        ranked=r["discovery"]["ranked"],
        trace=r["trace"],
    )
    return d, codes


def check(path):
    with path.open("x", encoding="utf-8") as file:
        for index, columns in enumerate([COLUMNS, MULTI, COLUMNS, MULTI], 1):

            def log(event, **fields):
                print(
                    json.dumps(
                        dict(
                            event=event,
                            trial=index,
                            format="北京" if columns == COLUMNS else "六城",
                            review="合成状态，非用户审核",
                            **fields
                        ),
                        ensure_ascii=False,
                    ),
                    file=file,
                    flush=True,
                )

            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / "test.csv"
                fixture(p, columns)
                with serve(tmp, review_path=p) as c:
                    t = create(c, "2027-03-19", "2027-03-20")
                    first, codes = suggest(c, t, log, 7)
                    fixture(p, columns, codes[0])
                    action(c, t, "publish", code=409, draft_id=first["id"], accept=True)
                    assert not read(c, t)["published"]
                    log("revoked", code=codes[0], http=409)
                    second, new = suggest(c, t, log, 6)
                    assert codes[0] not in new
                    action(c, t, "publish", draft_id=second["id"], accept=True)
                    saved = read(c, t)
                    assert (
                        saved["version"] == 1
                        and saved["published"]["ideas"] == second["ideas"]
                    )
                    assert "合成测试" not in saved["published"]["markdown"]
                    p.write_text("invalid\n")
                    assert c.get("/api/health").json()["beijing_catalog"]["count"] == 0
                    assert read(c, t)["published"] == saved["published"]
                    log("PASS", version=1, malformed_count=0)
                    print("PASS", index, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("log", type=Path)
    check(parser.parse_args().log)
