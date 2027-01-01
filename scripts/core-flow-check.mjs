import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
const base = process.env.TLS_URL || "http://127.0.0.1:8811";
if (!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base))
  throw Error("This unreleased flow check is local only.");
const out = "test-results/core-flow-20261123";
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({
  headless: true,
  executablePath:
    process.env.TLS_CHROME ||
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
});
const page = await browser.newPage({
  viewport: { width: 390, height: 844 },
  hasTouch: true,
  isMobile: true,
  reducedMotion: "reduce",
});
const member = await browser.newPage({
  viewport: { width: 375, height: 812 },
  hasTouch: true,
  isMobile: true,
  reducedMotion: "reduce",
});
const errors = [],
  checks = [];
for (const p of [page, member])
  p.on("pageerror", (e) => errors.push(e.message));
const button = (p, name) => p.getByRole("button", { name, exact: true });
const input = (p, name) => p.locator(`dialog [name="${name}"]`);
async function next(p) {
  await p.locator('dialog button[type="submit"]').click();
  await p.waitForFunction(
    () => !document.querySelector('dialog button[type="submit"]')?.disabled,
  );
}
async function save(p) {
  await p.locator('dialog button[type="submit"]').click();
  await p.locator("dialog").waitFor({ state: "hidden" });
}
async function data(p) {
  return p.evaluate(async () => {
    const r = await fetch("/api/trips/" + localStorage.tls_trip, {
      headers: { "X-Identity": localStorage.tls_identity },
    });
    return r.json();
  });
}
try {
  await page.goto(base);
  await button(page, "创建旅行").click();
  await input(page, "destination").fill("杭州");
  await next(page);
  await next(page);
  await input(page, "person").fill("小林");
  await next(page);
  assert.equal(await input(page, "name").inputValue(), "杭州，一起慢慢走");
  await next(page);
  await next(page);
  await page
    .getByRole("heading", { name: "你的旅行偏好", exact: true })
    .waitFor();
  await button(page, "先跳过，直接进入行程").click();
  await page.locator('.preparation[data-stage="invite"]').waitFor();
  assert.equal(await button(page, "正式版").count(), 0);
  assert.equal((await data(page)).members[0].preferences, null);
  await page.screenshot({ path: out + "/01-invite-first.png" });
  assert.equal(
    await page
      .locator('.tabs [data-tab="同行需求"]')
      .evaluate((el) => getComputedStyle(el).backgroundColor),
    "rgba(0, 0, 0, 0)",
  );
  checks.push("suggested-name-and-preparation-after-skip");
  await button(page, "先自己开始，朋友之后再加入").click();
  await page.reload();
  await page.locator('.preparation[data-stage="place"]').waitFor();
  checks.push("solo-start-persists-without-requiring-members");
  await button(page, "邀请朋友").click();
  const invite = await input(page, "url").inputValue();
  assert.equal(await input(page, "url").getAttribute("readonly"), "");
  // Explicit clipboard denial fixture, not an assertion about the OS clipboard.
  await page.evaluate(() =>
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: async () => {
          throw Error("denied in test");
        },
      },
    }),
  );
  await button(page, "复制邀请链接").click();
  assert.match(await page.locator(".invite-copy-status").innerText(), /长按/);
  assert.equal(await input(page, "url").inputValue(), invite);
  await button(page, "取消").click();
  checks.push("invite-context-and-copy-fallback");
  await member.goto(invite);
  await member.locator(".invite-summary").waitFor();
  assert.match(await member.locator(".invite-summary").innerText(), /杭州/);
  await input(member, "person").fill("小夏");
  await button(member, "加入旅行").click();
  await button(member, "先跳过，直接进入行程").click();
  await page.locator('.preparation[data-stage="place"]').waitFor();
  await page
    .locator(".prep-heading > span")
    .filter({ hasText: "2 人同行" })
    .waitFor();
  assert.match(await page.locator(".prep-status").first().innerText(), /0\/2/);
  checks.push("join-updates-preparation-without-forcing-preferences");
  let generationRequests = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/action") && r.postDataJSON()?.op === "generate")
      generationRequests++;
  });
  await button(page, "审核发布").click();
  await page.locator('.paper [data-action="generate"]').click();
  await page.locator('.preparation[data-stage="place"]').waitFor();
  assert.equal(generationRequests, 0);
  await button(page, "添加预约 / 截图").click();
  await input(page, "place").fill("未核对的小店");
  await button(page, "下一步：确认").click();
  await save(page);
  assert.equal(
    await page.locator(".preparation").getAttribute("data-stage"),
    "place",
  );
  checks.push("empty-and-unconfirmed-inputs-do-not-start-generation");
  await button(page, "添加一个想去的地方").click();
  await input(page, "place").fill("西湖");
  await save(page);
  await page.locator('.preparation[data-stage="ready"]').waitFor();
  const place = (await data(page)).materials.find((m) => m.place === "西湖");
  assert.equal(place.confirmed, true);
  assert.equal(place.booked, false);
  await page.screenshot({ path: out + "/02-ready.png", fullPage: true });
  await button(page, "整理第一版行程").click();
  const summary = await page.locator(".readiness").innerText();
  for (const re of [/0\/2/, /小林、?小夏|小林、小夏/, /未核对/, /日期还没定/])
    assert.match(summary, re);
  await page.screenshot({ path: out + "/03-generate-summary.png" });
  let failOnce = true;
  await page.route("**/api/trips/*/action", (r) => {
    if (r.request().postDataJSON()?.op === "generate" && failOnce) {
      failOnce = false;
      return r.fulfill({
        status: 503,
        json: { detail: "explicit test failure" },
      });
    }
    return r.continue();
  });
  await page.locator('dialog textarea[name="text"]').fill("希望晚一点出门");
  await page.locator('dialog button[type="submit"]').click();
  await page.locator(".form-error").filter({ hasText: "暂时不可用" }).waitFor();
  assert.equal(await input(page, "text").inputValue(), "希望晚一点出门");
  await save(page);
  await page
    .locator("article.stop h3")
    .filter({ hasText: "西湖" })
    .waitFor({ timeout: 30000 });
  assert.equal(
    await page.locator(".paper").getAttribute("data-section"),
    "行程",
  );
  assert.equal(
    await page.locator('[data-view="draft"]').getAttribute("class"),
    "primary",
  );
  const t = await data(page);
  assert.equal(t.version, 0);
  assert.equal(t.published, null);
  assert.ok(t.draft.items.some((i) => i.place === "西湖"));
  assert.ok(!t.draft.items.some((i) => i.place === "未核对的小店"));
  assert.ok(t.members.every((m) => m.preferences === null));
  assert.equal(generationRequests, 2); // one explicit 503 fixture, one actual SDK run
  await page.screenshot({ path: out + "/04-first-draft.png" });
  checks.push(
    "single-place-keeps-booking-semantics",
    "transparent-incomplete-readiness",
    "generation-error-keeps-input-and-retries",
    "actual-sdk-draft-opens-without-publishing",
  );
  await button(page, "正式版").click();
  await button(page, "查看第一版草稿").click();
  await page.locator("article.stop").first().waitFor();
  for (const [width, height] of [
    [320, 568],
    [390, 844],
    [844, 390],
  ]) {
    await page.setViewportSize({ width, height });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
  }
  checks.push("no-empty-published-dead-end", "three-phone-sizes");
  assert.deepEqual(errors, []);
  await fs.writeFile(
    out + "/report.json",
    JSON.stringify(
      {
        passed: true,
        base,
        checks,
        errors,
        fixtures: ["clipboard denied", "one 503 generation response"],
        published: false,
      },
      null,
      2,
    ),
  );
  console.log(
    `PASS: ${checks.length} local core-flow checks; two members, actual SDK generation, no publication.`,
  );
} catch (e) {
  await page.screenshot({ path: out + "/failure.png" });
  console.error(e);
  process.exitCode = 1;
} finally {
  await browser.close();
}
