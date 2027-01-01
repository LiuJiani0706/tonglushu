// Three independent mobile sessions. All positive trip actions go through the visible UI.
// Read-only API checks verify persistence. Negative requests probe documented role guards.
import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
const base = process.env.TLS_URL || "http://127.0.0.1:19864";
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(base)) throw Error("Loopback only");
const out = process.env.TLS_QA_OUT || "test-results/collaboration";
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({
  headless: true,
  ...(process.env.TLS_CHROME ? { executablePath: process.env.TLS_CHROME } : {}),
});
const errors = [];
const log = (step, fields = {}) =>
  console.log(
    JSON.stringify({ at: new Date().toISOString(), step, ...fields }),
  );
const roles = ["小禾", "小南", "小舟"];
const pages = [];
let phase = "startup";
function stage(s) {
  phase = s;
  log(s);
}
const btn = (page, name) => page.getByRole("button", { name, exact: true });
const field = (p, n) => p.locator(`dialog [name="${n}"]`);
const next = (p) => p.locator('dialog button[type="submit"]').click();
const fill = (p, k, v) => field(p, k).fill(v);
function visible(p, s) {
  return p.locator(s).waitFor({ state: "visible" });
}
async function shot(p, tag) {
  const center = {
    "03-reviewed": ".run-trace",
    "05-diff": ".review-summary",
    "06-reminder": ".my-reminder",
    "07-response": ".message",
  }[tag];
  if (center)
    await p
      .locator(center)
      .first()
      .evaluate((e) => e.scrollIntoView({ block: "center" }));
  else await p.evaluate(() => window.scrollTo(0, 0));
  const over = await p.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  assert(over <= 1, "mobile overflow " + tag);
  await p.screenshot({
    path: path.join(out, tag + ".png"),
    fullPage: false,
    animations: "disabled",
  });
}
async function save(p) {
  await next(p);
  await p
    .locator(
      "dialog[open] .form-error:not([hidden]),body:has(dialog:not([open]))",
    )
    .first()
    .waitFor({ state: "attached" });
  if (await p.locator("dialog[open]").count())
    throw Error(
      "form rejected: " +
        (await p.locator(".form-error").textContent()).slice(0, 100),
    );
}
async function snapshot(p) {
  return p.evaluate(async () => {
    const r = await fetch("/api/trips/" + localStorage.tls_trip, {
      headers: { "X-Identity": localStorage.tls_identity },
    });
    if (!r.ok) throw Error("snapshot HTTP " + r.status);
    return r.json();
  });
}
async function guard(p, payload, status) {
  const got = await p.evaluate(
    async (data) =>
      (
        await fetch("/api/trips/" + localStorage.tls_trip + "/action", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Identity": localStorage.tls_identity,
          },
          body: JSON.stringify({ key: crypto.randomUUID(), ...data }),
        })
      ).status,
    payload,
  );
  assert.equal(got, status, payload.op);
  log("blocked", { operation: payload.op, http: got });
}
async function prefs(p, i) {
  await p.getByRole("heading", { name: "你的旅行偏好", exact: true }).waitFor();
  await p
    .locator(
      `dialog input[name=pace][value="${["适中", "轻松", "特种兵"][i]}"]`,
    )
    .check();
  await next(p);
  await fill(p, "interests", ["建筑", "摄影", "公园"][i]);
  await next(p);
  if (i === 1) await fill(p, "earliest_start", "11:00");
  if (i === 2) await fill(p, "max_stops", "2");
  await next(p);
  await fill(p, "budget", String(300 + i * 50));
  await field(p, "budget_scope").selectOption("每人总额");
  await next(p);
  await fill(p, "diet", ["清淡", "素食", "面食"][i]);
  await save(p);
}
async function createTrip(owner, date, name) {
  await btn(owner, "创建旅行").click();
  await owner.locator('[data-destination="北京"]').click();
  await next(owner);
  await owner.locator('dialog input[value="known"]').check();
  await fill(owner, "start", date);
  await fill(owner, "end", date);
  await next(owner);
  await fill(owner, "person", roles[0]);
  await next(owner);
  await fill(owner, "name", name);
  await next(owner);
  await next(owner);
  await prefs(owner, 0);
}
async function prepare(owner, b, c, date) {
  await owner.goto(base);
  await visible(owner, ".home-empty");
  await createTrip(owner, date, "北京同行测试");
  await btn(owner, "邀请朋友").click();
  const link = await field(owner, "url").inputValue();
  assert.equal(new URL(link).origin, base);
  await btn(owner, "取消").click();
  await Promise.all(
    [b, c].map(async (p, k) => {
      await p.goto(link);
      await visible(p, "dialog .invite-summary strong");
      await fill(p, "person", roles[k + 1]);
      await next(p);
      await prefs(p, k + 1);
    }),
  );
  const states = await Promise.all(pages.map(snapshot));
  assert.equal(new Set(states.map((x) => x.me)).size, 3);
  assert.equal(new Set(states.map((x) => x.id)).size, 1);
  for (const t of states) {
    assert.equal(t.members.length, 3);
    assert.equal(
      t.members.find((m) => m.name === roles[1]).preferences.earliest_start,
      "11:00",
    );
    assert.equal(
      t.members.find((m) => m.name === roles[2]).preferences.max_stops,
      2,
    );
    assert.equal(
      new Set(t.members.map((m) => m.preferences.interests)).size,
      3,
    );
  }
  assert(!states[1].invite && !states[2].invite);
  await guard(b, { op: "generate", mode: "real", text: "不应生成" }, 403);
  log("joined", { members: 3, preferences: 3, isolated: true });
}
async function material(p, place, time, date, booked) {
  await btn(p, "添加资料 / 截图").click();
  await fill(p, "place", place);
  await field(p, "kind").selectOption(booked ? "预约" : "用户补充");
  await fill(p, "date", date);
  await fill(p, "time", time);
  await p.locator("dialog details.optional summary").click();
  await fill(p, "source", "合成行程，非真实订单");
  await btn(p, "下一步：确认").click();
  if (booked) await field(p, "booked").check();
  await field(p, "confirmed").check();
  await save(p);
}
async function submitRun(p, text, target) {
  await field(p, "mode").selectOption("真实模型推理");
  await fill(p, "text", text);
  if (target) await field(p, "target_item_id").selectOption(target);
  const accepted = p.waitForResponse(
    (r) =>
      r.url().endsWith("/action") &&
      r.request().postDataJSON().op === "generate",
  );
  await save(p);
  const rid = (await (await accepted).json()).run_id;
  assert(rid);
  const deadline = Date.now() + 250000;
  while (Date.now() < deadline) {
    const t = await snapshot(p);
    const run = t.runs.find((x) => x.id === rid);
    if (run?.status === "running") {
      await p.waitForTimeout(500);
      continue;
    }
    assert.equal(run?.mode, "real");
    assert.equal(run.planner, "jiuwenswarm");
    log("execution", {
      id: run.id,
      status: run.status,
      planner: run.planner,
      mode: run.mode,
      version: t.version,
      trace: run.trace,
      error: run.error?.slice(0, 150),
    });
    assert.equal(run.status, "succeeded");
    assert.equal(t.draft.run_id, run.id);
    assert.equal(run.target_item_id || "", target || "");
    for (const step of [
      "jiuwenswarm",
      "auditor",
      "inspect_schedule",
      "planner",
    ])
      assert(
        run.trace.some((x) => x.step === step && x.status === "succeeded"),
        step,
      );
    await visible(p, ".run-trace");
    await p
      .locator(".run-trace")
      .filter({ hasText: "inspect_schedule" })
      .waitFor();
    return t;
  }
  throw Error("generation did not finish");
}
async function answer(p, decision) {
  await btn(p, "查看并回答").click();
  assert.equal(
    await p.locator("dialog input[name=decision]:checked").count(),
    0,
  );
  await p.locator(`dialog input[value="${decision}"]`).check();
  await save(p);
}
async function publish(p, version) {
  await btn(p, "审核并发布").click();
  assert.equal(await field(p, "accept").isChecked(), false);
  await field(p, "accept").check();
  await save(p);
  await Promise.all(
    pages.map((x) => btn(x, "正式版 v" + version).waitFor({ timeout: 20000 })),
  );
  const results = await Promise.all(pages.map(snapshot));
  for (const t of results) {
    assert.deepEqual(t.published, results[0].published);
    assert.equal(t.history.length, version);
    assert.equal(t.version, version);
    assert(!t.draft);
  }
  log("published", {
    version,
    observers: 3,
    items: results[0].published.items.map((i) => [i.place, i.time]),
  });
  return results[0].published;
}
async function main() {
  const health = await (await fetch(base + "/api/health")).json();
  assert(
    health.real_configured &&
      health.planner === "jiuwenswarm" &&
      health.reminders,
  );
  const widths = [390, 375, 430];
  for (const width of widths) {
    const p = await browser.newPage({
      viewport: { width, height: 844 },
      hasTouch: true,
      isMobile: true,
      reducedMotion: "reduce",
      timezoneId: "Asia/Shanghai",
    });
    p.setDefaultTimeout(12500);
    p.on("pageerror", (e) => errors.push(e.name));
    pages.push(p);
  }
  const [a, b, c] = pages;
  const now = new Date(Date.now() + 8 * 3600000);
  const at = now.getUTCHours() * 60 + now.getUTCMinutes();
  // Around 10:30 the usual booking cannot fit a new reminder within 1–1440 minutes.
  const booking = at >= 625 && at < 630 ? "10:45" : "10:30";
  if (at >= 630) now.setUTCDate(now.getUTCDate() + 1);
  const date = now.toISOString().slice(0, 10);
  stage("create and concurrent joins");
  await prepare(a, b, c, date);
  stage("review sources");
  await btn(a, "资料").click();
  await material(a, "测试馆", booking, date, true);
  await material(a, "测试公园", "15:00", date, false);
  await material(a, "测试晚餐", "18:00", date, false);
  await visible(b, ".preparation[data-stage=ready]");
  assert.equal(await b.locator("[data-action=generate]").count(), 0);
  await btn(a, "行程").click();
  await shot(a, "01-ready");
  stage("real initial draft");
  await btn(a, "整理第一版行程").click();
  let t = await submitRun(a, "请保留所有三站和原时刻，检查可行性。");
  assert.equal(t.interactions.length, 2);
  assert.equal(t.version, 0);
  assert.deepEqual(
    t.draft.items.map((i) => i.time),
    [booking, "15:00", "18:00"],
  );
  await visible(a, "[data-blocked=publish]");
  await btn(b, "查看并回答").waitFor();
  await shot(b, "02-decisions");
  const first = t.draft;
  const other = t.interactions.find(
    (q) => q.target_member_id !== t.members.find((m) => m.name === "小南").id,
  );
  await guard(
    b,
    {
      op: "answer",
      interaction_id: other.id,
      run_id: other.run_id,
      draft_id: other.draft_id,
      decision: "accept",
    },
    403,
  );
  await guard(b, { op: "publish", draft_id: first.id, accept: true }, 403);
  await guard(a, { op: "publish", draft_id: first.id, accept: true }, 409);
  stage("concurrent accept and reject");
  await Promise.all([answer(b, "accept"), answer(c, "reject")]);
  t = await snapshot(a);
  assert.deepEqual(t.interactions.map((q) => q.status).sort(), [
    "approved",
    "rejected",
  ]);
  await guard(a, { op: "publish", draft_id: first.id, accept: true }, 409);
  await a
    .locator("[data-blocked=publish]")
    .filter({ hasText: "拒绝" })
    .waitFor();
  await btn(a, "编辑草稿").click();
  await fill(a, "note1", "保留公园，可自行休息");
  await save(a);
  const revised = await snapshot(a);
  assert.notEqual(revised.draft.id, first.id);
  assert(
    revised.interactions.length === 2 &&
      revised.interactions.every((x) => x.status === "waiting"),
  );
  await guard(a, { op: "publish", draft_id: first.id, accept: true }, 409);
  await guard(
    c,
    {
      op: "answer",
      interaction_id: other.id,
      run_id: other.run_id,
      draft_id: other.draft_id,
      decision: "accept",
    },
    409,
  );
  stage("two new approvals and separate publication");
  await Promise.all([answer(b, "accept"), answer(c, "accept")]);
  assert.equal((await snapshot(a)).version, 0);
  await btn(a, "审核并发布").waitFor();
  await a.locator(".run-trace summary").click();
  await shot(a, "03-reviewed");
  const v1 = await publish(a, 1);
  await b.reload();
  await b.locator(".stop").first().waitFor();
  assert.equal(
    await b
      .locator(
        '[data-action=generate],[data-action=publish],[data-action^="adjust:"]',
      )
      .count(),
    0,
  );
  await shot(b, "04-member-v1");
  await adjustments(a, b, c, v1, date);
  await switchTrip(a, date);
  assert.deepEqual(errors, []);
  log("PASS", {
    participants: "3 isolated automated browser sessions",
    javascript_errors: errors.length,
  });
}
try {
  await main();
} catch (e) {
  console.error(
    "FAILED",
    phase,
    (e.stack || String(e))
      .split("\n")
      .slice(0, 12)
      .join("\n")
      .replace(/\?invite=[\w-]+/g, "?invite=masked")
      .replaceAll(process.cwd(), "<repo>")
      .replace(/file:\/\/[^ ]+\/scripts\//g, "<repo>/scripts/"),
  );
  for (const [i, p] of pages.entries()) {
    const err = await p
      .locator("dialog[open] .form-error")
      .textContent({ timeout: 200 })
      .catch(() => "");
    if (err) console.error("form", i, err.slice(0, 110));
  }
  process.exitCode = 1;
} finally {
  await browser.close();
}

async function adjustments(a, b, c, v1, date) {
  stage("private reminder");
  const booked = Date.parse(date + "T" + v1.items[0].time + ":00+08:00");
  const lead = Math.floor((booked - Date.now() - 15000) / 60000);
  assert(lead >= 1 && lead <= 1440, "choose a booking within 24 hours");
  await btn(b, "提醒我").click();
  await fill(b, "lead_minutes", String(lead));
  await save(b);
  await visible(b, ".my-reminder");
  const pending = (await snapshot(b)).reminders[0];
  assert.equal(pending.status, "scheduled");
  assert.equal((await snapshot(a)).reminders.length, 0);
  assert.equal((await snapshot(c)).reminders.length, 0);
  log("scheduled", { trigger_at: pending.trigger_at });
  stage("private draft and two suggestions");
  const park = b.locator(".stop").filter({ hasText: "测试公园" });
  await btn(park, "提个调整").click();
  assert.match(await b.locator("#suggestion").inputValue(), /测试公园/);
  const request = "测试公园延迟30分钟，其他行程不动。";
  await b.locator("#suggestion").fill(request);
  await c.locator("#suggestion").fill("请保留晚餐时间");
  await Promise.all([b, c].map((p) => p.locator("#suggest button").click()));
  const card = a.locator(".message").filter({ hasText: request });
  await card.waitFor();
  await a.locator(".message").filter({ hasText: "请保留晚餐时间" }).waitFor();
  assert.deepEqual((await snapshot(a)).published, v1);
  await btn(card, "带入生成").click();
  assert.equal(await field(a, "text").inputValue(), request);
  const t = await submitRun(a, request, v1.items[1].id);
  assert.deepEqual(t.published, v1);
  assert.equal(t.draft.items[1].time, "15:30");
  for (const n of [0, 2]) assert.deepEqual(t.draft.items[n], v1.items[n]);
  await btn(b, "草稿 · 待审核").waitFor();
  assert.equal(await park.locator(".stop-time").innerText(), "15:00");
  await btn(a, "审核发布").click();
  await a.locator(".review-summary").filter({ hasText: "15:30" }).waitFor();
  await shot(a, "05-diff");
  await Promise.all([answer(b, "accept"), answer(c, "accept")]);
  await btn(a, "审核并发布").waitFor();
  await b
    .locator(".my-reminder")
    .filter({ hasText: "预约提醒已到" })
    .waitFor({ timeout: 95000 });
  const fired = (await snapshot(b)).reminders[0];
  assert.equal(fired.status, "fired");
  assert(Date.parse(fired.fired_at) >= Date.parse(fired.trigger_at));
  assert.equal(await c.locator(".my-reminder").count(), 0);
  await shot(b, "06-reminder");
  log("fired", { trigger_at: fired.trigger_at, fired_at: fired.fired_at });
  // A fired reminder remains in history. A new one must take precedence.
  await btn(b, "修改提醒").click();
  await fill(b, "lead_minutes", "1");
  await save(b);
  const updated = (await snapshot(b)).reminders;
  assert.deepEqual(
    updated.map((x) => x.status),
    ["fired", "scheduled"],
  );
  // The dialog close event triggers the rerender on the next browser frame.
  const scheduled = b.locator(".my-reminder").filter({ hasText: "将于" });
  await scheduled.waitFor();
  assert.match(await scheduled.innerText(), /提醒我/);
  await b.reload();
  await scheduled.waitFor();
  assert.equal((await snapshot(b)).reminders.at(-1).id, updated[1].id);
  assert.equal((await snapshot(c)).reminders.length, 0);
  log("rescheduled after delivery", { trigger_at: updated[1].trigger_at });
  stage("one member offline during publication");
  await c.context().setOffline(true);
  await visible(c, ".offline");
  assert.equal(
    await c
      .locator(".stop")
      .filter({ hasText: "测试公园" })
      .locator(".stop-time")
      .innerText(),
    "15:00",
  );
  try {
    await btn(a, "审核并发布").click();
    await field(a, "accept").check();
    await save(a);
    await btn(b, "正式版 v2").waitFor();
    await btn(c, "正式版 v1").waitFor();
  } finally {
    await c.context().setOffline(false);
  }
  await btn(c, "正式版 v2").waitFor();
  await c.locator(".offline").waitFor({ state: "hidden" });
  const v2 = (await snapshot(a)).published;
  assert.equal(v2.version, 2);
  for (const p of pages) {
    const state = await snapshot(p);
    assert.deepEqual(state.published, v2);
    assert.equal(state.history.length, 2);
    assert.equal(state.requests.filter((q) => q.responded_by).length, 0);
    assert.equal(
      await p
        .locator(".stop")
        .filter({ hasText: "测试公园" })
        .locator(".stop-time")
        .innerText(),
      "15:30",
    );
  }
  assert.equal((await snapshot(b)).reminders.at(-1).status, "cancelled");
  assert.equal(await b.locator(".my-reminder").count(), 0);
  log("published", {
    version: 2,
    cancelled_old_reminder: true,
    offline_recovered: true,
    observers: 3,
  });
  await btn(card, "回应建议").click();
  await field(a, "status").selectOption("已纳入");
  await fill(a, "explanation", "第二版公园改为下午三点半");
  await save(a);
  await b
    .locator(".message")
    .filter({ hasText: "第二版公园改为下午三点半" })
    .waitFor();
  const replies = (await snapshot(b)).requests;
  assert.equal(replies.filter((x) => x.responded_by).length, 1);
  assert.equal(replies.find((x) => x.text === request).response_version, 2);
  await shot(b, "07-response");
  stage("scoped removal and stale blocking");
  const station = a.locator(".stop").filter({ hasText: "测试公园" });
  await btn(station, "只调整这站").click();
  assert.equal(await field(a, "target_item_id").inputValue(), v2.items[1].id);
  // Irreconcilable instructions must never result in a new draft.
  await fill(a, "text", "取消测试公园，同时将它延迟30分钟。");
  await save(a);
  await btn(a, "重试此任务").waitFor({ timeout: 245000 });
  const failed = await snapshot(a);
  const rejected = failed.runs.at(-1);
  assert.equal(rejected.mode, "real");
  assert.equal(rejected.planner, "jiuwenswarm");
  assert.equal(rejected.status, "failed");
  assert(
    rejected.trace.some(
      (x) => x.step === "inspect_schedule" && x.status === "succeeded",
    ),
  );
  assert(
    rejected.trace.some(
      (x) => x.step === "planner" && x.status === "succeeded",
    ),
  );
  assert(!failed.draft);
  assert.deepEqual(failed.published, v2);
  await b.locator(".run-status").filter({ hasText: "草稿生成失败" }).waitFor();
  assert.equal(await b.locator("[data-action=retry]").count(), 0);
  log("intent conflict prevented", {
    id: rejected.id,
    error: rejected.error,
    mode: rejected.mode,
    planner: rejected.planner,
    trace: rejected.trace,
    version: failed.version,
  });
  await btn(a, "重试此任务").click();
  assert.equal(await field(a, "target_item_id").inputValue(), v2.items[1].id);
  const cancel = "下午取消测试公园，保留预约和晚餐。";
  const stale = await submitRun(a, cancel, v2.items[1].id);
  await c.locator("#suggestion").fill("晚餐地点保持原样");
  await c.locator("#suggest button").click();
  await btn(a, "草稿 · 待审核").click();
  await a.locator(".itinerary .offline").waitFor();
  assert.equal(await a.locator("[data-action=publish]").count(), 0);
  await guard(
    a,
    { op: "publish", draft_id: stale.draft.id, accept: true },
    409,
  );
  await btn(a, "正式版 v2").click();
  await btn(station, "只调整这站").click();
  const last = await submitRun(a, cancel, v2.items[1].id);
  assert.deepEqual(last.draft.items, [v2.items[0], v2.items[2]]);
  assert.equal(last.interactions.length, 1);
  await answer(b, "accept");
  await btn(a, "草稿 · 待审核").click();
  const v3 = await publish(a, 3);
  assert.deepEqual(v3.items, [v2.items[0], v2.items[2]]);
  await c.reload();
  await btn(c, "正式版 v3").waitFor();
  assert.equal(await c.locator(".stop").count(), 2);
  await shot(c, "08-final");
}

// Delay the actual first trip response until another trip is already on screen.
async function switchTrip(p, date) {
  stage("switch trips with pending read");
  const url = base + "/api/trips/" + (await snapshot(p)).id;
  let release, ready;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  const held = new Promise((resolve) => {
    ready = resolve;
  });
  await p.route(
    url,
    async (route) => {
      const response = await route.fetch();
      ready(response.status());
      await gate;
      await route.fulfill({ response });
    },
    { times: 1 },
  );
  await p.evaluate(() => window.dispatchEvent(new Event("focus")));
  try {
    assert.equal(
      await Promise.race([held, p.waitForTimeout(6000).then(() => 0)]),
      200,
    );
    await btn(p, "我的旅行").click();
    await p.locator(".trip-row").waitFor();
    await createTrip(p, date, "第二趟独立行程");
    await p
      .getByRole("heading", { name: "第二趟独立行程", exact: true })
      .waitFor();
    const delivered = p.waitForResponse(url);
    release();
    assert.equal((await delivered).status(), 200);
    await p.evaluate(
      () =>
        new Promise((r) =>
          requestAnimationFrame(() => requestAnimationFrame(r)),
        ),
    );
    assert.equal(
      await p.locator(".trip-head h1").innerText(),
      "第二趟独立行程",
    );
    assert.equal(await p.locator(".stop").count(), 0);
    const second = await snapshot(p);
    assert.equal(second.name, "第二趟独立行程");
    assert.equal(second.members.length, 1);
    await btn(p, "我的旅行").click();
    await btn(
      p.locator(".trip-row").filter({ hasText: "北京同行测试" }),
      "打开路书",
    ).click();
    await btn(p, "正式版 v3").waitFor();
    assert.equal(await p.locator(".stop").count(), 2);
    log("delayed reply ignored", { trips: 2, restored_version: 3 });
  } finally {
    release();
  }
}
