import { chromium } from "playwright";
import fs from "node:fs/promises";
import assert from "node:assert/strict";
const base = process.env.TLS_URL || "http://127.0.0.1:8811";
const out = "test-results/questions-20261123";
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({
  headless: true,
  executablePath:
    process.env.TLS_CHROME ||
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
});
const context = await browser.newContext({
  viewport: { width: 1280, height: 900 },
});
const page = await context.newPage();
const errors = [],
  checks = [];
page.on("pageerror", (e) => errors.push(e.message));
const submit = (p) => p.locator('dialog button[type="submit"]');
const input = (p, key) => p.locator(`dialog [name="${key}"]`);
async function next(p) {
  await submit(p).click();
  await p.waitForFunction(
    () => !document.querySelector('dialog button[type="submit"]')?.disabled,
  );
}
async function enter(p) {
  await p.goto(base);
  const notice = p.getByRole("button", { name: "确定访问", exact: true });
  await p.locator("#app .top").or(notice).first().waitFor();
  if (await notice.isVisible()) await notice.click();
  await p.getByRole("button", { name: "创建旅行", exact: true }).click();
}
async function count(p, n) {
  await p
    .locator(".question-count")
    .filter({ hasText: `第 ${n} 步` })
    .waitFor();
  assert.equal(await p.locator(".question-step:visible").count(), 1);
}
async function myPreferences(p) {
  return p.evaluate(async () => {
    const r = await fetch(
      (window.TLS_API_BASE || "/api") + "/trips/" + localStorage.tls_trip,
      { headers: { "X-Identity": localStorage.tls_identity } },
    );
    const t = await r.json();
    return t.members.find((m) => m.id === t.me).preferences;
  });
}
async function openPreferences(p) {
  const entry = p.locator('.preparation [data-action="preferences"]');
  if (await entry.isVisible()) {
    await entry.click();
    return;
  }
  await p.locator(".trip-options > summary").click();
  await p.getByRole("button", { name: "我的偏好", exact: true }).click();
}
try {
  await enter(page);
  await count(page, 1);
  assert.equal(await input(page, "destination").inputValue(), "");
  await next(page);
  assert.match(await page.locator(".form-error").innerText(), /先填/);
  await page.locator('[data-destination="杭州"]').click();
  assert.equal(
    await page
      .locator('[data-destination="杭州"]')
      .getAttribute("aria-pressed"),
    "true",
  );
  await input(page, "destination").dispatchEvent("keydown", {
    key: "Enter",
    isComposing: true,
  });
  await count(page, 1);
  await page.screenshot({
    animations: "disabled",
    path: out + "/01-destination.png",
  });
  const before = await page.locator("dialog").boundingBox();
  const timing = await page.evaluate(() => {
    const form = document.querySelector("dialog form");
    form.requestSubmit();
    form.requestSubmit();
    return document
      .querySelector(".question-stage")
      .getAnimations({ subtree: true })
      .map((a) => a.effect.getTiming().duration);
  });
  assert.ok(timing.includes(90), "exit animation actually runs");
  await page.waitForFunction(
    () => !document.querySelector('dialog button[type="submit"]').disabled,
  );
  await count(page, 2);
  assert.deepEqual(
    await page.locator("dialog").boundingBox(),
    before,
    "dialog frame remains still",
  );
  await page.locator('input[value="known"]').check();
  await input(page, "start").fill("2026-12-05");
  await input(page, "end").fill("2026-12-04");
  await next(page);
  assert.match(await page.locator(".form-error").innerText(), /不能早于/);
  await input(page, "end").fill("2027-03-01");
  await next(page);
  assert.match(await page.locator(".form-error").innerText(), /60 天/);
  await input(page, "end").fill("2026-12-07");
  await page.screenshot({
    animations: "disabled",
    path: out + "/02-dates.png",
  });
  await next(page);
  await input(page, "person").fill("小舟");
  await page.evaluate(() => {
    document.querySelector("dialog").close();
    document.querySelector('[data-action="create"]').click();
  });
  await count(page, 3);
  assert.equal(await input(page, "person").inputValue(), "小舟");
  assert.ok(await page.locator('input[value="known"]').isChecked());
  await next(page);
  await page.locator(".name-suggestion").click();
  await next(page);
  await count(page, 5);
  assert.match(
    await page.locator(".question-recap").innerText(),
    /杭州，一起慢慢走/,
  );
  await page.getByRole("button", { name: "修改目的地", exact: true }).click();
  await page.waitForFunction(
    () => !document.querySelector('dialog button[type="submit"]').disabled,
  );
  await input(page, "destination").fill("苏州");
  for (let i = 0; i < 4; i++) await next(page);
  assert.match(await page.locator(".question-recap").innerText(), /苏州/);
  await page.screenshot({
    animations: "disabled",
    path: out + "/03-confirm.png",
  });
  checks.push(
    "single-question-and-required",
    "ime-enter",
    "animation-and-fixed-frame",
    "rapid-next-guard",
    "date-validation",
    "draft-and-radio-recovery",
    "review-edit",
  );
  let createCount = 0,
    createBody;
  await page.route("**/api/trips", async (route) => {
    if (route.request().method() === "POST") {
      createCount++;
      createBody = route.request().postDataJSON();
      await new Promise((resolve) => setTimeout(resolve, 300));
    }
    await route.continue();
  });
  await page.evaluate(() => {
    const f = document.querySelector("dialog form");
    f.requestSubmit();
    f.requestSubmit();
  });
  await page.keyboard.press("Escape");
  assert.ok(
    await page.locator("dialog").isVisible(),
    "in-flight create stays visible",
  );
  await page
    .getByRole("heading", { name: "你的旅行偏好", exact: true })
    .waitFor();
  assert.equal(createCount, 1);
  assert.equal(createBody.destination, "苏州");
  assert.equal(createBody.start, "2026-12-05");
  await count(page, 1);
  await page.locator('[name="pace"][value="轻松"]').check();
  await page.screenshot({
    animations: "disabled",
    path: out + "/04-preferences.png",
  });
  await next(page);
  await input(page, "wish").fill("拙政园");
  await page
    .getByRole("button", { name: "先跳过，直接进入行程", exact: true })
    .click();
  await page.locator("dialog").waitFor({ state: "hidden" });
  assert.equal(await myPreferences(page), null);
  await page.reload();
  await page.locator(".paper").waitFor();
  assert.ok(
    !(await page.locator("dialog").isVisible()),
    "skip persists across reload",
  );
  await openPreferences(page);
  await count(page, 2);
  assert.equal(await input(page, "wish").inputValue(), "拙政园");
  assert.ok(await page.locator('[name="pace"][value="轻松"]').isChecked());
  await next(page);
  await input(page, "limits").fill("不爬山");
  await next(page);
  await input(page, "budget").fill("-1");
  await next(page);
  assert.ok(await page.locator(".form-error").isVisible());
  await input(page, "budget").fill("0");
  await input(page, "budget_scope").selectOption("每人总额");
  await next(page);
  await input(page, "diet").fill("清淡");
  let rejectOnce = true;
  await page.route("**/action", (r) =>
    rejectOnce && r.request().postDataJSON()?.op === "preferences"
      ? ((rejectOnce = false),
        r.fulfill({ status: 503, json: { detail: "test outage" } }))
      : r.continue(),
  );
  await next(page);
  assert.match(await page.locator(".form-error").innerText(), /暂时不可用/);
  assert.equal(await input(page, "diet").inputValue(), "清淡");
  await submit(page).click();
  await page.locator("dialog").waitFor({ state: "hidden" });
  const prefs = await myPreferences(page);
  assert.deepEqual(prefs, {
    pace: "轻松",
    wish: "拙政园",
    limits: "不爬山",
    budget: "0",
    budget_scope: "每人总额",
    currency: "CNY",
    diet: "清淡",
  });
  await openPreferences(page);
  await count(page, 1);
  assert.ok(await page.locator('[name="pace"][value="轻松"]').isChecked());
  checks.push(
    "single-create-request",
    "automatic-preferences",
    "skip-without-saving",
    "skip-reload",
    "resume-preferences",
    "budget-validation",
    "save-error-retry",
    "saved-preferences-reopen",
  );

  const mobile = await browser.newPage({
    viewport: { width: 390, height: 844 },
    reducedMotion: "reduce",
  });
  mobile.on("pageerror", (e) => errors.push(e.message));
  await enter(mobile);
  await input(mobile, "destination").fill("成都");
  await mobile.screenshot({
    animations: "disabled",
    path: out + "/05-mobile-create.png",
  });
  await next(mobile);
  assert.equal(
    await mobile
      .locator(".question-stage")
      .evaluate((el) => el.getAnimations({ subtree: true }).length),
    0,
  );
  await next(mobile);
  await input(mobile, "person").fill("小雨");
  await next(mobile);
  await input(mobile, "name").fill("周末一起去散步");
  await next(mobile);
  let pendingDates;
  mobile.on("request", (r) => {
    if (r.url().endsWith("/api/trips") && r.method() === "POST")
      pendingDates = r.postDataJSON();
  });
  await submit(mobile).click();
  await mobile
    .getByRole("heading", { name: "你的旅行偏好", exact: true })
    .waitFor();
  assert.equal(pendingDates.start, "");
  assert.equal(pendingDates.end, "");
  for (const [width, height] of [
    [375, 812],
    [390, 844],
    [768, 1024],
    [844, 390],
  ]) {
    await mobile.setViewportSize({ width, height });
    assert.ok(
      await mobile.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    const box = await mobile.locator("button.question-skip").boundingBox();
    assert.ok(
      box.y >= 0 && box.y + box.height <= height,
      `skip reachable at ${width}`,
    );
  }
  await mobile.setViewportSize({ width: 390, height: 844 });
  await mobile.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );
  await mobile.screenshot({
    animations: "disabled",
    path: out + "/06-mobile-preferences.png",
  });
  await mobile
    .getByRole("button", { name: "先跳过，直接进入行程", exact: true })
    .click();
  assert.equal(await myPreferences(mobile), null);
  checks.push(
    "reduced-motion",
    "undecided-dates",
    "four-mobile-viewports",
    "skip-always-reachable",
  );
  assert.deepEqual(errors, []);
  await fs.writeFile(
    out + "/report.json",
    JSON.stringify(
      { passed: true, base, checks, errors, exitAnimationMs: timing },
      null,
      2,
    ),
  );
  console.log(
    `PASS: ${checks.length} question-flow checks, desktop/mobile, real saves + explicit error fixture.`,
  );
} catch (e) {
  await page.screenshot({ animations: "disabled", path: out + "/failure.png" });
  console.error(e);
  process.exitCode = 1;
} finally {
  await browser.close();
}
