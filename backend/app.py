import asyncio, os, json, hashlib
from copy import deepcopy
from pathlib import Path
from datetime import date
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Header, Body, HTTPException, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from .domain import *
from .models import Plan
from . import beijing_catalog, routing
from .receipts import KINDS, decode_image, apple_extract, ocr_engine

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
from . import store, reminders, decisions
from .cloud_store import StoreConflict, StoreUnavailable


@asynccontextmanager
async def lifespan(app):
    with store.transaction() as c:
        for t in store.all_trips(c):
            for r in t["runs"]:
                if r["status"] == "running":
                    r.update(status="failed", error="服务重启中断，请重试")
            store.save(c, t)
    swarm = os.getenv("TLS_PLANNER") in {"swarm", "jiuwenswarm"}
    platform = None
    if swarm:
        from . import sdk_setup
        from openjiuwen.core.runner import Runner

        if os.getenv("TLS_PLANNER") == "jiuwenswarm":
            from .platform_team import Platform

            platform = Platform(Runner.start)
            await platform.service.start()
        else:
            await Runner.start()
    wakeup = asyncio.Event() if os.getenv("TLS_STORE") != "cloudbase" else None
    timer = asyncio.create_task(reminders.serve(wakeup)) if wakeup else None
    try:
        yield {"reminder_wakeup": wakeup, "platform": platform}
    finally:
        if timer:
            timer.cancel()
            await asyncio.gather(timer, return_exceptions=True)
        if swarm:
            try:
                if platform:
                    await platform.service.close()
            finally:
                await Runner.stop()


app = FastAPI(title="同路书", lifespan=lifespan)
allowed_origins = [
    s.strip() for s in os.getenv("TLS_ALLOWED_ORIGINS", "").split(",") if s.strip()
]
if allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Identity"],
    )


@app.exception_handler(StoreConflict)
async def store_conflict(req, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(StoreUnavailable)
async def store_unavailable(req, exc):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(ValidationError)
async def invalid(req, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=422, content={"detail": "结构化数据不符合要求，请核对字段"}
    )


def token(x):
    require(x and len(x) >= 16, "缺少设备身份", 401)
    return x


def text(b, k, default="", limit=2000):
    v = b.get(k, default)
    require(isinstance(v, str) and len(v) <= limit, f"{k} 内容过长或类型错误")
    return v.strip()


@app.get("/api/health")
def health():
    catalogs = {city: beijing_catalog.info(city) for city in beijing_catalog.city_catalog.CITIES}
    return {
        "ok": True,
        "real_configured": bool(os.getenv("MODEL_API_KEY")),
        "engine": "openJiuwen Workflow",
        "ocr": ocr_engine(),
        "public_lookup": os.getenv("TLS_PUBLIC_LOOKUP") == "1",
        "planner": os.getenv("TLS_PLANNER", "baseline"),
        "stop_order": "day_time_v1",
        "beijing_catalog": catalogs["北京"],
        "city_catalogs": catalogs,
        "reminders": os.getenv("TLS_STORE") != "cloudbase",
    }


@app.get("/api/trips")
def trips(x_identity: str = Header(default="")):
    token(x_identity)
    with store.transaction() as c:
        return [
            {
                "id": t["id"],
                "name": t["name"],
                "destination": t["destination"],
                "version": t["version"],
            }
            for t in store.all_trips(c)
            if any(m["token"] == x_identity and m["active"] for m in t["members"])
        ]


@app.post("/api/trips")
def create(b: dict = Body(), x_identity: str = Header(default="")):
    token(x_identity)
    name = text(b, "name", limit=100)
    dest = text(b, "destination", limit=100)
    person = text(b, "person", limit=60)
    require(name and dest and person, "请填写旅行名称、目的地和你的称呼")
    start = text(b, "start")
    end = text(b, "end")
    if start or end:
        try:
            require(
                date.fromisoformat(end) >= date.fromisoformat(start),
                "结束日期不能早于出发日期",
            )
            require(
                (date.fromisoformat(end) - date.fromisoformat(start)).days < 60,
                "Demo 支持最多60天",
            )
        except ValueError:
            raise HTTPException(422, "日期格式无效")
    key = b.get("key")
    if key is not None:
        require(isinstance(key, str) and 8 <= len(key) <= 100, "创建请求标识无效")
    # Retrying the same create request selects the same record in either store.
    trip_id = (
        uid()
        if key is None
        else hashlib.sha256(json.dumps([x_identity, key]).encode()).hexdigest()[:32]
    )
    mid = uid()
    t = dict(
        id=trip_id,
        name=name,
        destination=dest,
        start=start,
        end=end,
        owner=mid,
        invite=uid(),
        invite_active=True,
        version=0,
        revision=0,
        members=[
            dict(id=mid, name=person, token=x_identity, active=True, preferences=None)
        ],
        materials=[],
        requests=[],
        draft=None,
        published=None,
        history=[],
        runs=[],
        tasks=[],
        expenses=[],
        events=[],
        dedupe={},
    )
    with store.transaction() as c:
        existing = store.get(c, trip_id) if key else None
        if existing:
            creator = member(existing, x_identity)
            require(
                existing["owner"] == creator["id"]
                and creator["name"] == person
                and all(
                    existing[k] == t[k] for k in ("name", "destination", "start", "end")
                ),
                "本次创建已提交，请查看已有旅行或使用新的请求标识",
                409,
            )
            return public(existing, creator)
        store.save(c, t)
    return public(t, t["members"][0])


@app.post("/api/demo")
def demo(bg: BackgroundTasks, x_identity: str = Header(default="")):
    from .demo import seed

    created = create(
        dict(
            name="北京，慢慢走",
            destination="北京",
            person="小林",
            start="2026-12-05",
            end="2026-12-07",
        ),
        x_identity,
    )
    with store.transaction() as c:
        t = seed(store.get(c, created["id"]))
        store.save(c, t)
    action(
        t["id"], bg, dict(op="generate", mode="mock", text="", key=uid()), x_identity
    )
    return {"id": t["id"]}


@app.get("/api/invitations/{invite}")
def invitation(invite: str):
    require(len(invite) == 32, "邀请已撤销或不存在", 404)
    with store.transaction() as c:
        t = next((t for t in store.all_trips(c) if t["invite"] == invite), None)
        require(t and t["invite_active"], "邀请已撤销或不存在", 404)
        return {
            **{k: t[k] for k in ("name", "destination", "start", "end")},
            "member_count": sum(m["active"] for m in t["members"]),
        }


@app.post("/api/join")
def join(b: dict = Body(), x_identity: str = Header(default="")):
    token(x_identity)
    with store.transaction() as c:
        t = next(
            (t for t in store.all_trips(c) if t["invite"] == b.get("invite")), None
        )
        require(t and t["invite_active"], "邀请已撤销或不存在", 404)
        m = next((m for m in t["members"] if m["token"] == x_identity), None)
        if m and m["active"]:
            return public(t, m)
        if not m:
            name = text(b, "person", limit=60)
            require(name, "请填写称呼")
            m = dict(
                id=uid(), name=name, token=x_identity, active=True, preferences=None
            )
            t["members"].append(m)
        else:
            m["active"] = True
        audit(t, m, "加入旅行")
        store.save(c, t)
        return public(t, m)


@app.get("/api/trips/{id}")
def read(id: str, x_identity: str = Header(default="")):
    with store.transaction() as c:
        t = store.get(c, id)
        m = member(t, x_identity)
        result = public(t, m)
        result["balances"] = balances(t)
        return result


async def execute(id, run_id, platform=None):
    from .workflow import run_workflow

    with store.transaction() as c:
        t = store.get(c, id)
        run = next(r for r in t["runs"] if r["id"] == run_id)
        snapshot = deepcopy(t)

    request_error = None

    def update(stage, **event):
        nonlocal request_error
        if event.get("step") == "request_time" and event.get("status") == "failed":
            request_error = stage
        with store.transaction() as c:
            t = store.get(c, id)
            r = next(r for r in t["runs"] if r["id"] == run_id)
            r["stages"].append({"stage": stage, "at": now()})
            if event:
                r.setdefault("trace", []).append(
                    {
                        k: event[k]
                        for k in ("step", "status", "elapsed_ms", "tool")
                        if k in event
                    }
                )
            store.save(c, t)

    try:
        if run["mode"] == "real":
            require(
                all(
                    os.getenv(k)
                    for k in ["MODEL_API_KEY", "MODEL_NAME", "MODEL_BASE_URL"]
                ),
                "真实模式需在 .env 配置 MODEL_API_KEY、MODEL_NAME、MODEL_BASE_URL；可先选择 Mock 演示",
                409,
            )
        result = await asyncio.wait_for(
            run_workflow(
                snapshot,
                deepcopy(run),
                update,
                **({"platform": platform} if platform else {}),
            ),
            timeout=240 if run.get("planner") in {"swarm", "jiuwenswarm"} else 120,
        )
        raw = result
        result = Plan.model_validate(raw).model_dump()
        if raw.get("routing"):
            result["routing"]=raw["routing"]
        if run.get("strategy")=="dynamic":
            for key in ("ideas","periods"):
                if key in raw:
                    result[key]=raw[key]
        elif run.get("strategy") in ("beijing","city"):
            result["ideas"]=beijing_catalog.keep_ideas(result,raw)
            run["discovery"]=raw["discovery"]
        elif (snapshot.get("published") or {}).get("ideas"):
            result["ideas"]=beijing_catalog.keep_ideas(result,snapshot["published"])
        protect_plan(result, snapshot)
        validate_run_times(result, run, snapshot)
        result.update(
            id=uid(),
            base_version=run["base_version"],
            mode=run["mode"],
            run_id=run_id,
            stale=False,
        )
        preview = dict(snapshot, draft=result)
        questions = decisions.questions(preview)
        if run["planner"] == "jiuwenswarm" and questions:
            from .platform_team import controls

            await controls(dict(preview, interactions=questions), platform=platform)
            update(
                "JiuwenSwarm 登记成员确认", step="team_questions", status="succeeded"
            )
        with store.transaction() as c:
            t = store.get(c, id)
            r = next(r for r in t["runs"] if r["id"] == run_id)
            require(
                t["version"] == run["base_version"]
                and planning_revision(t) == run["base_planning_revision"],
                "协作数据已变化，请重新生成",
                409,
            )
            result["markdown"] = plan_markdown(result)
            result["changes"] = changes(t["published"], result)
            t["draft"] = result
            t["interactions"] = questions
            if run["mode"] == "real":
                r["original_explanation"] = result["explanation"]
            if run.get("discovery"):
                r["discovery"]=run["discovery"]
            r.update(status="succeeded", completed=now())
            store.save(c, t)
    except Exception as exc:
        with store.transaction() as c:
            t = store.get(c, id)
            r = next(r for r in t["runs"] if r["id"] == run_id)
            # 不记录供应商异常正文，避免密钥/材料进入日志。
            r.update(
                status="failed",
                error=request_error or (
                    exc.detail
                    if isinstance(exc, HTTPException)
                    else "工作流失败："
                    + type(exc).__name__
                    + "。请检查模型配置或重试；原行程已保留。"
                ),
                completed=now(),
            )
            store.save(c, t)


@app.post("/api/trips/{id}/action")
def action(
    id: str,
    bg: BackgroundTasks,
    b: dict = Body(),
    x_identity: str = Header(default=""),
    request: Request = None,
):
    with store.transaction() as c:
        t = store.get(c, id)
        m = member(t, x_identity)
        op = b.get("op")
        key = b.get("key")
        require(
            op
            in [
                "preferences",
                "remind",
                "answer",
                "booking_change",
                "request",
                "respond",
                "material",
                "delete_material",
                "generate",
                "edit",
                "publish",
                "restore",
                "task",
                "expense",
                "void_expense",
                "invite",
                "leave",
            ],
            "未知操作",
        )
        require(isinstance(key, str) and 8 <= len(key) <= 100, "缺少请求幂等标识")
        dkey = m["id"] + ":" + key
        if dkey in t["dedupe"]:
            return t["dedupe"][dkey]
        result = {"ok": True}
        if op in {"edit", "restore", "publish", "answer", "booking_change"}:
            require(
                not any(r["status"] == "running" for r in t["runs"]),
                "请等待当前整理结束",
                409,
            )
        if op == "booking_change":
            from .booking_changes import confirm
            confirm(t,m,b)
            result["draft_id"] = t["draft"]["id"]
        elif op == "preferences":
            p = b.get("preferences")
            require(isinstance(p, dict), "偏好无效")
            require(p.get("pace") in ["不确定", "特种兵", "适中", "轻松"], "节奏无效")
            require(
                p.get("budget_scope")
                in ["每人总额", "每人日均", "全队总额", "全队日均", "不确定"],
                "预算口径无效",
            )
            budget = p.get("budget", "")
            import re

            require(
                budget == ""
                or re.fullmatch(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", str(budget))
                and len(str(budget)) <= 32,
                "预算须为非负数字或留空",
            )
            require(p.get("currency") == "CNY", "仅支持 CNY")
            require(len(json.dumps(p)) < 5000, "偏好过长")
            require(
                all(
                    isinstance(p.get(k, ""), str)
                    for k in ("wish", "limits", "diet", "interests", "avoid")
                ),
                "偏好应为文字",
            )
            from .receipts import clean_time

            earliest = p.get("earliest_start", "")
            require(
                isinstance(earliest, str) and clean_time(earliest) == earliest,
                "最早出发时间须为 HH:MM 或留空",
            )
            cap = p.get("max_stops")
            require(
                cap is None or type(cap) is int and 1 <= cap <= 100,
                "每天最多站数须为 1 到 100 的整数",
            )
            m["preferences"] = p
        elif op == "request":
            q = text(b, "text")
            require(q, "请输入建议")
            t["requests"].append(
                dict(
                    id=uid(),
                    member_id=m["id"],
                    name=m["name"],
                    text=q,
                    status="待处理",
                    at=now(),
                )
            )
        elif op == "answer":
            decisions.answer(t, m, b)
        elif op == "respond":
            organizer(t, m)
            q = next((q for q in t["requests"] if q["id"] == b.get("id")), None)
            require(q, "建议不存在", 404)
            decision = text(b, "status")
            require(decision in ["待讨论", "已纳入", "暂不安排"], "处理结果无效")
            reason = text(b, "explanation", limit=2000)
            require(reason, "请写明处理原因，方便同行人理解")
            q.update(
                status=decision,
                explanation=reason,
                responded_by=m["name"],
                responded_at=now(),
                response_version=t["version"],
            )
            if t["draft"]:
                t["draft"]["requirements"] = requirements(t, t["draft"]["items"])
        elif op == "material":
            sid = b.get("id")
            old = next((s for s in t["materials"] if s["id"] == sid), None)
            require(
                not sid or old and not old.get("deleted"), "资料不存在或已删除", 404
            )
            if old:
                require(not old.get("superseded") and not old.get("change_id"),
                        "变更记录受保护，请通过预约已变更更新",409)
                require(
                    old["owner"] == m["id"] or t["owner"] == m["id"],
                    "无权修改资料",
                    403,
                )
            image = b.get("image", old.get("image") if old else None)
            if image is not None and image != "":
                decode_image(image)
            ticket_type = text(
                b, "ticket_type", old.get("ticket_type", "") if old else ""
            )
            require(not ticket_type or ticket_type in KINDS, "凭证类型无效")
            source_date = text(b, "source_date")
            if source_date:
                try:
                    date.fromisoformat(source_date)
                except ValueError:
                    raise HTTPException(422, "来源日期无效")
            place = text(b, "place", limit=150)
            cutoff = text(b, "cutoff")
            tm = text(b, "time")
            dt = text(b, "date")
            import re

            require(
                all(
                    not v or re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v)
                    for v in [cutoff, tm]
                ),
                "时间格式应为 HH:MM",
            )
            if dt:
                try:
                    date.fromisoformat(dt)
                except ValueError:
                    raise HTTPException(422, "日期无效")
            for flag in ("confirmed", "booked", "shared", "closed"):
                require(type(b.get(flag, False)) is bool, f"{flag} 须为布尔值")
            confirmed = b.get("confirmed", False)
            require(not confirmed or place, "确认前请填写具体地点")
            require(
                (b.get("lat") is None) == (b.get("lng") is None), "经纬度须成对填写"
            )
            s = dict(
                id=sid if old else uid(),
                owner=old["owner"] if old else m["id"],
                place=place,
                date=dt,
                time=tm,
                cutoff=cutoff,
                kind=text(b, "kind"),
                source_date=source_date,
                source=text(b, "source"),
                note=text(b, "note"),
                booked=bool(b.get("booked")),
                shared=bool(b.get("shared")),
                image=image,
                confirmed=confirmed,
                deleted=False,
                lat=b.get("lat"),
                lng=b.get("lng"),
            )
            for k, low, high in [("lat", -90, 90), ("lng", -180, 180)]:
                require(
                    s[k] is None
                    or isinstance(s[k], (int, float))
                    and low <= s[k] <= high,
                    "坐标无效",
                )
            if b.get("buffer_minutes") is not None:
                buffer = b["buffer_minutes"]
                require(
                    type(buffer) is int and 0 <= buffer <= 1440 and cutoff,
                    "请提供截止时刻和 0 到 1440 分钟的缓冲",
                )
                s["buffer_minutes"] = buffer
            for field in ("duration_minutes", "transit_minutes"):
                value = b.get(field)
                if value is not None:
                    require(
                        type(value) is int and 1 <= value <= 1440,
                        "分钟数须为 1 到 1440 的整数",
                    )
                    s[field] = value
            origin_id = text(b, "from_source_id", limit=100)
            if origin_id or "transit_minutes" in s:
                origin = next((x for x in t["materials"] if x["id"] == origin_id), None)
                require(
                    "transit_minutes" in s
                    and dt
                    and s["source"]
                    and origin
                    and origin_id != s["id"]
                    and origin["confirmed"]
                    and not origin["deleted"]
                    and origin["date"] == dt,
                    "交通耗时须注明依据并对应同日的已确认出发地点",
                )
                s["from_source_id"] = origin_id
                s["from_place"] = origin["place"]
            if b.get("closed"):
                require(dt and s["source"], "闭馆须注明日期和依据")
                s["closed"] = True
            if ticket_type:
                require(KINDS[ticket_type] == s["kind"], "资料与凭证类型不符")
                s["ticket_type"] = ticket_type
            digest = hashlib.sha256(
                (image or json.dumps([place, dt, tm, s["kind"]])).encode()
            ).hexdigest()
            s["digest"] = digest
            duplicate = next(
                (
                    x
                    for x in t["materials"]
                    if (
                        x.get("digest") == digest
                        or (
                            s["confirmed"]
                            and s["booked"]
                            and dt
                            and tm
                            and place
                            and x.get("confirmed")
                            and x.get("booked")
                            and all(
                                x.get(k) == s[k]
                                for k in ("owner", "place", "kind", "date", "time")
                            )
                        )
                    )
                    and not x.get("deleted")
                    and x["id"] != s["id"]
                ),
                None,
            )
            require(not duplicate, "疑似重复资料，请编辑已有记录", 409)
            if old:
                t["materials"][t["materials"].index(old)] = s
            else:
                t["materials"].append(s)
            result["id"] = s["id"]
        elif op == "delete_material":
            s = next((s for s in t["materials"] if s["id"] == b.get("id")), None)
            require(s, "资料不存在", 404)
            require(not (s.get("change_id") and t.get("pending_booking")),
                    "请先发布预约变更",409)
            require(s["owner"] == m["id"] or t["owner"] == m["id"], "无权删除", 403)
            s.update(deleted=True, image=None, confirmed=False)
        elif op == "generate":
            organizer(t, m)
            strategy=b.get("strategy","existing")
            require(strategy in ("existing","beijing","city","dynamic"),"未知整理方式")
            require(not t.get("pending_booking") or strategy=="dynamic",
                    "请从预约变更草稿调整后续，或先审核发布",409)
            require(strategy!="existing" or has_input(t), "请先确认一个具体地点或填写想去的地方")
            mode = b.get("mode", "mock")
            require(mode in ["mock", "real"], "模式无效")
            require(
                not any(r["status"] == "running" for r in t["runs"]),
                "已有任务运行中",
                409,
            )
            planner = os.getenv("TLS_PLANNER", "baseline") if mode == "real" else "mock"
            require(
                planner in {"baseline", "swarm", "jiuwenswarm", "mock"}
                and (mode == "mock" or planner != "mock"),
                "规划配置无效",
                409,
            )
            target = text(b, "target_item_id", limit=100)
            discovery={}
            if strategy in ("beijing","city"):
                from .beijing import admission
                discovery=admission(t,b,planner,text(b,"text"))
            if strategy=="dynamic":
                from .dynamic import admission
                discovery=admission(t,b,planner,target,text(b,"text"))
            elif target:
                require(
                    planner in {"swarm", "jiuwenswarm"}
                    and t["published"]
                    and any(
                        i["id"] == target and i["status"] in {"计划", "候选"}
                        for i in t["published"]["items"]
                    ),
                    "请选择可调整的正式条目，并启用双 Agent 规划",
                )
            r = dict(
                id=uid(),
                planner=planner,
                target_item_id=target,
                mode=mode,
                status="running",
                stages=[],
                base_version=t["version"],
                base_revision=t["revision"] + 1,
                base_planning_revision=planning_revision(t) + 1,
                member_id=m["id"],
                request=text(b, "text"),
                at=now(),
                **discovery,
            )
            t["runs"].append(r)
            result["run_id"] = r["id"]
            bg.add_task(
                execute,
                id,
                r["id"],
                getattr(request.state, "platform", None) if request else None,
            )
        elif op == "edit":
            organizer(t, m)
            require(
                t["draft"] and t["draft"]["id"] == b.get("draft_id"),
                "草稿已变化，请刷新",
                409,
            )
            plan = Plan.model_validate(b.get("plan")).model_dump()
            booked = {
                i["id"]: i
                for i in effective_items(t)
                if i["status"] == "已预订"
            }
            require(
                all(
                    any(
                        j["id"] == i
                        and j["status"] == "已预订"
                        and j["place"] == x["place"]
                        and j["time"] == x["time"]
                        and j["day"] == x["day"]
                        for j in plan["items"]
                    )
                    for i, x in booked.items()
                ),
                "已预订项目须保留；请先核实预约变更",
            )
            protect_plan(plan, t)
            draft = t["draft"]
            if draft.get("ideas"):
                plan["ideas"] = beijing_catalog.keep_ideas(plan,draft)
            if draft.get("routing"):
                opt=routing.inherit(draft["routing"],choice=b.get("route_mode",""))
                same=not schedule_changed(draft,plan) and opt["mode"]==draft["routing"]["mode"]
                reasons={d:v["reason"] for d,v in draft["routing"]["days"].items()} if same else {}
                plan["routing"]=routing.describe(plan,t,opt,reasons)
            recheck(plan,t)
            source_run = next(
                (r for r in t["runs"] if r["id"] == draft.get("run_id")), None
            )
            if schedule_changed(draft, plan):
                if source_run and not draft.get("restored_from"):
                    source_run.setdefault("original_explanation", draft["explanation"])
                plan["explanation"] = MANUAL_EXPLANATION
                draft["manually_adjusted"] = True
            else:
                # The editor owns the stops and notes, not the generated summary.
                plan["explanation"] = draft["explanation"]
            if draft.get("manually_adjusted"):
                plan["periods"] = carried_periods(plan, draft)
            if draft.get("manually_adjusted") and not draft.get("restored_from"):
                review_manual_times(plan, source_run, t)
            t["draft"].update(plan)
            t["draft"].update(
                id=uid(),
                stale=False,
                changes=changes(t["published"], plan),
            )
        elif op == "publish":
            organizer(t, m)
            require(t["draft"], "没有草稿", 409)
            d = t["draft"]
            if d.get("ideas") and not t.get("published"):
                current = beijing_catalog.catalog(t["destination"])
                require(
                    all(x["revision"]==current["revision"] and x["status"]==current["status"] for x in d["ideas"].values()),
                    "目的地资料版本已更新，请刷新后重新生成推荐。",409,
                )
            require(
                not d.get("stale"),
                "资料或需求已变化，请编辑保存以重新审核，或重新生成",
                409,
            )
            protect_plan(d, t)
            require(
                d["id"] == b.get("draft_id") and d["base_version"] == t["version"],
                "草稿过期，请重新生成或审核",
                409,
            )
            source_run = next((r for r in t["runs"] if r["id"] == d.get("run_id")), None)
            validate_publish_times(d, source_run, t)
            refresh_plan_text(d, source_run, t)
            require(
                b.get("accept") is True or not d["findings"],
                "请明确接受未解决审核事项",
                409,
            )
            confirmations = t.get("interactions", [])
            require(
                all(decisions.status(t, q) == "approved" for q in confirmations),
                "成员尚未同意、已拒绝或确认过期，请检查并调整草稿",
                409,
            )
            if confirmations:
                d["decisions"] = deepcopy(confirmations)
            t["interactions"] = []
            for f in d["findings"]:
                if f["status"] != "已解决":
                    f["status"] = "明确接受"
            t["version"] += 1
            if t.get("pending_booking"):
                d["booking_change"]=t.pop("pending_booking")
                t.setdefault("booking_changes",[]).append(d["booking_change"])
            d["markdown"] = plan_markdown(d)
            t["published"] = deepcopy(d)
            t["published"].update(version=t["version"], published_at=now())
            t["history"].append(deepcopy(t["published"]))
            t["draft"] = None
            # Publication is not a per-member decision. Preserve explicit replies.
        elif op == "restore":
            organizer(t, m)
            h = next(
                (h for h in t["history"] if h["version"] == b.get("version")), None
            )
            require(h, "历史版本不存在", 404)
            require(not t.get("pending_booking") and not any(
                h["version"]<=change["version"] for change in t.get("booking_changes",[])
            ),"此版本早于已确认的预约变更，不能恢复旧预约",409)
            t["draft"] = deepcopy(h)
            t["draft"].pop("booking_change",None)
            t["draft"].update(
                id=uid(),
                base_version=t["version"],
                restored_from=h["version"],
                explanation=f"恢复历史 v{h['version']}；发布后保留历史记录",
                stale=False,
            )
            protect_plan(t["draft"], t)
            if h.get("routing"):
                t["draft"]["routing"]=routing.describe(t["draft"],t,routing.inherit(h["routing"]))
            recheck(t["draft"], t)
            t["draft"]["changes"] = changes(t["published"], t["draft"])
        elif op == "remind":
            wakeup = (
                getattr(request.state, "reminder_wakeup", None) if request else None
            )
            require(wakeup is not None, "当前部署不支持定时提醒", 409)
            result["id"] = reminders.schedule(t, m, b)
            bg.add_task(reminders.notify, wakeup)
        elif op == "task":
            task = next((x for x in t["tasks"] if x["id"] == b.get("id")), None)
            if b.get("id"):
                require(task, "事项不存在，请刷新", 404)
            if task:
                require(
                    not task["personal"] or task["creator"] == m["id"],
                    "这是其他成员的个人事项",
                    403,
                )
                require(
                    not task["assignee"] or task["assignee"] == m["id"],
                    "已由其他成员负责",
                    409,
                )
                a = b.get("state")
                require(a in ["claim", "release", "done", "unneeded"], "事项状态无效")
                task.update(
                    assignee=None if a == "release" else m["id"],
                    state={
                        "claim": "已认领",
                        "release": "未认领",
                        "done": "完成",
                        "unneeded": "不需要",
                    }[a],
                )
            else:
                title = text(b, "title", limit=100)
                require(title, "请填写事项")
                t["tasks"].append(
                    dict(
                        id=uid(),
                        title=title,
                        personal=bool(b.get("personal")),
                        creator=m["id"],
                        assignee=None,
                        state="未认领",
                    )
                )
        elif op == "expense":
            cents = b.get("cents")
            require(
                type(cents) == int and 0 < cents <= 100_000_000,
                "金额须为正数且不超过100万元",
            )
            active = [x["id"] for x in t["members"] if x["active"]]
            participants = b.get("participants", [])
            require(
                isinstance(participants, list)
                and all(isinstance(i, str) and i in active for i in participants)
                and len(participants) == len(set(participants)),
                "分摊人含无效成员或重复成员",
            )
            ids = [i for i in active if i in b.get("participants", [])]
            require(ids and b.get("payer") in active, "请选择有效付款人及分摊人")
            title = text(b, "title", limit=100)
            require(title, "请填写费用项目")
            require(b.get("currency", "CNY") == "CNY", "旅行结算币种为 CNY")
            dt = text(b, "date")
            require(dt, "请填写消费日期")
            try:
                date.fromisoformat(dt)
            except ValueError:
                raise HTTPException(422, "消费日期无效")
            old = next((e for e in t["expenses"] if e["id"] == b.get("id")), None)
            if b.get("id"):
                require(old and not old["void"], "账目已变化或已作废，请刷新", 409)
            if old:
                require(
                    old["creator"] == m["id"] or t["owner"] == m["id"],
                    "无权修改账目",
                    403,
                )
                old["void"] = True
            t["expenses"].append(
                dict(
                    id=uid(),
                    title=title,
                    cents=cents,
                    payer=b["payer"],
                    participants=ids,
                    shares=split(cents, ids),
                    creator=m["id"],
                    date=text(b, "date"),
                    void=False,
                )
            )
        elif op == "void_expense":
            e = next((e for e in t["expenses"] if e["id"] == b.get("id")), None)
            require(e, "账目不存在", 404)
            require(e["creator"] == m["id"] or t["owner"] == m["id"], "无权作废", 403)
            e["void"] = True
        elif op == "invite":
            organizer(t, m)
            t["invite_active"] = bool(b.get("active"))
        elif op == "leave":
            require(t["owner"] != m["id"], "组织者需保留旅行管理身份", 409)
            m["active"] = False
            for task in t["tasks"]:
                if task["assignee"] == m["id"]:
                    task.update(assignee=None, state="未认领")
        if op in {"edit", "restore", "booking_change"}:
            t["draft"].pop("decisions", None)
            t["draft"]["markdown"] = plan_markdown(t["draft"])
            t["interactions"] = decisions.questions(t)
        if op in {"publish", "delete_material", "material", "leave","booking_change"}:
            reminders.refresh(t)
        audit(t, m, op)
        t["dedupe"][dkey] = result
        store.save(c, t)
        return result


@app.post("/api/reference")
def reference(b: dict = Body(), x_identity: str = Header(default="")):
    with store.transaction() as con:
        t = store.get(con, text(b, "trip_id", limit=100))
        member(t, x_identity)
        require(os.getenv("TLS_PUBLIC_LOOKUP") == "1", "未启用公开查询", 409)
        kind = text(b, "kind", limit=10)
        require(kind in ("venue", "walk"), "查询类型无效")
        sources = {
            s["id"]: s for s in t["materials"] if s["confirmed"] and not s["deleted"]
        }
        destination = sources.get(text(b, "id", limit=100))
        origin = sources.get(text(b, "from_source_id", limit=100))
        require(destination and (kind != "walk" or origin), "只支持已核对且有效的资料")
    from .references import lookup

    return lookup(kind, destination, origin)


@app.post("/api/extract")
async def extract(b: dict = Body(), x_identity: str = Header(default="")):
    with store.transaction() as c:
        member(store.get(c, text(b, "trip_id", limit=100)), x_identity)
    image = b.get("image", "")
    raw = await asyncio.to_thread(decode_image, image)
    engine = ocr_engine()
    require(engine in {"model", "apple"}, "未配置识别方式", 409)
    try:
        if engine == "apple":
            return await asyncio.wait_for(apple_extract(raw), timeout=60)
        from .workflow import extract_image

        return await asyncio.wait_for(extract_image(image), timeout=60)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "图片识别失败，请核对模型配置或手动填写；原图仍在本地")


if os.getenv("TLS_API_ONLY") != "1":
    app.mount(
        "/",
        StaticFiles(directory=Path(__file__).resolve().parents[1] / "web", html=True),
        name="web",
    )
