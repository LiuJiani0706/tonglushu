// Real browser actions on a disposable loopback server. Only read state for assertions.
import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";

const [base, out, size, scenario] = process.argv.slice(2);
assert.match(base, /^http:\/\/127\.0\.0\.1:\d+$/);
const width = Number(size);
assert([375, 390, 430].includes(width));
await fs.mkdir(out);
const browser = await chromium.launch({
  headless: true,
  ...(process.env.TLS_CHROME ? { executablePath: process.env.TLS_CHROME } : {}),
});
const page = await browser.newPage({
  viewport: { width, height: 844 },
  isMobile: true,
  hasTouch: true,
  timezoneId: "Asia/Shanghai",
  reducedMotion: "reduce",
});
page.setDefaultTimeout(12000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.name));
await page.route("**/*", (route) =>
  new URL(route.request().url()).origin === base
    ? route.continue()
    : route.abort(),
);
const button = (name) => page.getByRole("button", { name, exact: true });
const field = (name) => page.locator('dialog[open] [name="' + name + '"]');
const next = () => page.locator('dialog[open] button[type="submit"]').click();
const event = async (step, data = {}) => {
  const row = { at: new Date().toISOString(), width, step, ...data };
  await fs.appendFile(
    path.join(out, "events.jsonl"),
    JSON.stringify(row) + "\n",
  );
  console.log(step);
};
async function shot(name, locator) {
  await locator.evaluate((e) => e.scrollIntoView({ block: "center" }));
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  );
  await page.screenshot({
    path: path.join(out, name + ".png"),
    animations: "disabled",
  });
}
async function state() {
  return page.evaluate(async () => {
    const r = await fetch("/api/trips/" + localStorage.tls_trip, {
      headers: { "X-Identity": localStorage.tls_identity },
    });
    if (!r.ok) throw Error("Read " + r.status);
    return r.json();
  });
}
async function create() {
  await page.goto(base);
  await button("创建旅行").click();
  const city = ["city","route"].includes(scenario) ? process.env.TLS_CITY : "北京";
  await page.locator(`[data-destination="${city}"]`).click();
  await next();
  await page.locator('dialog input[value="known"]').check();
  await field("start").fill("2027-03-20");
  await field("end").fill(scenario==="route"?"2027-03-20":"2027-03-21");
  await next();
  await field("person").fill("小禾");
  await next();
  await field("name").fill(city+(scenario==="route"?"一日游":"两日游"));
  await next();
  await next();
  if (["city","beijing","route"].includes(scenario)) {
    await button("先跳过，进入路书").click();
    return;
  }
  await button("填写我的偏好").click();
  await page.locator('dialog input[name=pace][value="适中"]').check();
  await next();
  await field("wish").fill("景山公园");
  for (let i = 0; i < 4; i++) await next();
  await page.locator("dialog[open]").waitFor({ state: "detached" });
  const start = button("先自己准备");
  if (await start.isVisible()) await start.click();
  if (["order", "paired", "sentence"].includes(scenario)) {
    await page.locator('.preparation [data-action="addMaterial"]').click();
    await button("手动填写").click();
    await field("place").fill("北海公园");
    await field("kind").selectOption("用户补充");
    await field("date").fill("2027-03-20");
    await button("下一步：确认").click();
    await field("confirmed").check();
    await next();
    await page.locator("dialog[open]").waitFor({ state: "detached" });
    await button("行程").click();
  }
  await button("整理第一版行程").click();
}
async function run(text, target, error) {
  await field("mode").selectOption("真实模型推理");
  if (target) assert.equal(await field("target_item_id").inputValue(), target);
  await field("text").fill(text);
  const accepted = page.waitForResponse(
    (r) =>
      r.url().endsWith("/action") &&
      r.request().postDataJSON().op === "generate",
  );
  await next();
  const id = (await (await accepted).json()).run_id;
  assert(id);
  const deadline = Date.now() + 260000;
  while (Date.now() < deadline) {
    const t = await state();
    const r = t.runs.at(-1);
    assert.equal(r.id, id);
    if (r.status === "running") {
      await page.waitForTimeout(300);
      continue;
    }
    assert.equal(r.mode, "real");
    assert.equal(r.planner, "jiuwenswarm");
    assert.equal(r.target_item_id, target);
    assert.equal(r.request, text);
    await event("request", {
      text,
      id,
      planner: r.planner,
      mode: r.mode,
      status: r.status,
      error: r.error,
      trace: r.trace,
      version: t.version,
      selected: t.published?.items.find((i) => i.id === target)?.place || "",
      draft: t.draft ? stops(t.draft) : [],
      published: t.published ? stops(t.published) : [],
    });
    if (error) {
      assert.equal(r.status, "failed");
      assert(!t.draft);
      assert(r.error.includes(error));
      const notice = page.locator(".run-status").filter({ hasText: error });
      await notice.waitFor();
      await shot(
        scenario === "order" ? "03-ordinal" : target ? "03-place" : "01-date",
        notice,
      );
      await button("修改要求并重试").click();
      assert.equal(await field("text").inputValue(), text);
      if (target)
        assert.equal(await field("target_item_id").inputValue(), target);
      await event("retry_kept_input", { selected: Boolean(target) });
    } else {
      assert.equal(r.status, "succeeded");
      for (const step of [
        "jiuwenswarm",
        "inspect_schedule",
        "auditor",
        "planner",
      ])
        assert(
          r.trace.some((x) => x.step === step && x.status === "succeeded"),
        );
      assert.equal(t.draft.run_id, id);
    }
    return t;
  }
  throw Error("generation timeout");
}
const stops = (plan) => plan.items.map((i) => [i.day, i.time, i.place]);
async function checkDay(clock) {
  const day = page.locator(".itinerary .day").filter({ hasText: "第 2 天" });
  await day.waitFor();
  const line = await day.innerText();
  assert(line.includes("景山公园") && line.includes(clock), line);
  return day;
}
async function publish(version, clock, expected = [[2, clock, "景山公园"]]) {
  await button("检查并发布").click();
  await button("审核并发布").click();
  await page.locator("dialog[open]").waitFor();
  if (await field("accept").count()) await field("accept").check();
  await button("发布正式版 v" + version).click();
  await page
    .locator(".heading .version")
    .filter({ hasText: "正式版 v" + version })
    .waitFor();
  const t = await state();
  assert.equal(t.version, version);
  assert.deepEqual(stops(t.published), expected);
  assert(!t.draft);
  if (clock) await checkDay(clock);
  await event("published", { version, rows: stops(t.published) });
  return t.published.items[0].id;
}
async function checkOrder() {
  await create();
  const mixed = await run(
    "第一天上午去北海公园，第二天下午15:00去景山公园",
    "",
  );
  assert.deepEqual(stops(mixed.draft), [
    [1, "", "北海公园"],
    [2, "15:00", "景山公园"],
  ]);
  assert.match(mixed.draft.explanation, /上午.*北海公园.*待定/);
  await page.locator('[data-day="all"]').click();
  await checkDay("15:00");
  await page
    .locator(".day")
    .filter({ hasText: "北海公园" })
    .filter({ hasText: "待定" })
    .waitFor();
  await shot("01-days", page.locator(".day").first());
  await button("更新草稿").click();
  const v1 = [
    [1, "17:00", "北海公园"],
    [1, "15:00", "景山公园"],
  ];
  const first = await run("第一天15:00去景山公园，第一天17:00去北海公园", "");
  assert.deepEqual(stops(first.draft), v1);
  const places = page.locator(".itinerary .day .stop h3");
  const times = page.locator(".itinerary .day .stop-time");
  await places.nth(1).filter({ hasText: "北海公园" }).waitFor();
  const bei = await publish(1, null, v1);
  await places.first().filter({ hasText: "景山公园" }).waitFor();
  assert.deepEqual(await times.allTextContents(), ["15:00", "17:00"]);
  await shot("02-order", page.locator(".day"));
  await page
    .locator(".day .stop")
    .filter({ hasText: "北海公园" })
    .getByRole("button", { name: "只调整这站" })
    .click();
  const scope = await field("target_item_id")
    .locator("option")
    .allTextContents();
  assert(scope[1].includes("景山公园") && scope[2].includes("北海公园"));
  const bad = await run("第一站改为18:00", bei, "序号");
  assert.deepEqual(stops(bad.published), v1);
  const corrected = await run("第二站改为18:00", bei);
  const v2 = [[1, "18:00", "北海公园"], v1[1]];
  assert.deepEqual(stops(corrected.draft), v2);
  await button("草稿 · 待审核").click();
  assert.equal(await publish(2, null, v2), bei);
  await page.reload();
  await page
    .locator(".heading .version")
    .filter({ hasText: "正式版 v2" })
    .waitFor();
  await places.nth(1).filter({ hasText: "北海公园" }).waitFor();
  assert.deepEqual(await times.allTextContents(), ["15:00", "18:00"]);
  await shot("04-reload", page.locator(".day"));
}
async function checkTimes() {
  await create();
  await run("明天，15:00去景山公园", "", "第几天");
  const first = await run("第二天下午，15:00去景山公园", "");
  assert.deepEqual(stops(first.draft), [[2, "15:00", "景山公园"]]);
  await shot("02-draft", await checkDay("15:00"));
  const target = await publish(1, "15:00");
  await button("只调整这站").click();
  const blocked = await run("把北海公园改为17:00", target, "地点");
  assert.deepEqual(stops(blocked.published), [[2, "15:00", "景山公园"]]);
  const updated = await run("改为17:00", target);
  assert.deepEqual(stops(updated.draft), [[2, "17:00", "景山公园"]]);
  await button("草稿 · 待审核").waitFor();
  await button("草稿 · 待审核").click();
  await checkDay("17:00");
  assert.equal(await publish(2, "17:00"), target);
  await page.reload();
  await page
    .locator(".heading .version")
    .filter({ hasText: "正式版 v2" })
    .waitFor();
  await shot("04-reload", await checkDay("17:00"));
}
try {
  if (scenario==="route") {
    const {checkRoute} = await import("./check_route_web.mjs");
    await checkRoute({page,out,width,create,state,button,field,next,shot,event});
  } else if (["city","beijing"].includes(scenario)) {
    const {checkBeijing} = await import("./check_beijing_web.mjs");
    await checkBeijing({page,out,width,create,state,button,field,next,shot,event,active:scenario==="city"});
  } else if (["solo", "paired", "manual", "sentence"].includes(scenario)) {
    const { checkNatural } = await import("./check_natural_times_web.mjs");
    await checkNatural({
      page,
      out,
      width,
      scenario,
      create,
      run,
      state,
      button,
      field,
      next,
      shot,
      event,
    });
  } else if (scenario === "order") await checkOrder();
  else await checkTimes();
  assert.deepEqual(errors, []);
  await event("PASS", {
    errors,
    afterReload: stops((await state()).published),
  });
} catch (err) {
  await event("FAILED", { kind: err.name, errors });
  await page.screenshot({ path: path.join(out, "diagnostic.png") });
  throw err;
} finally {
  await browser.close();
}
