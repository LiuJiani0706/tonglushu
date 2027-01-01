import { createRequire } from "node:module";
import fs from "node:fs/promises";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.TLS_PLAYWRIGHT || "playwright");
const base = process.env.TLS_URL || "http://127.0.0.1:8808";
const out = new URL("../test-results/", import.meta.url);
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({
  headless: true,
  channel: "chromium",
  ...(process.env.TLS_CHROME ? { executablePath: process.env.TLS_CHROME } : {}),
});
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
});
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
async function click(p, s) {
  const button = p.getByRole("button", {
    name: s,
    exact: true,
    includeHidden: true,
  });
  if (!(await button.isVisible())) {
    const details = button.locator("xpath=ancestor::details").last();
    if (await details.count())
      await details.locator(":scope > summary").click();
  }
  await button.click();
}
async function save(p) {
  await p.locator('dialog button[type="submit"]').click();
  await p.locator("dialog").waitFor({ state: "hidden" });
}
async function shot(p, n) {
  await p.screenshot({
    path: fileURLToPath(new URL(n, out)),
    fullPage: !n.includes("mobile"),
  });
}
async function fill(p, k, v) {
  const input = p.locator(`dialog [name="${k}"]`);
  if (await p.locator("dialog.question-dialog").count())
    await input.waitFor({ state: "visible" });
  else if (!(await input.isVisible()))
    await p.locator("dialog .optional > summary").click();
  await input.fill(v);
}
async function open(p, url) {
  await p.goto(url);
  // CloudBase's default test domain shows its own first-visit notice.
  // Use the visible confirmation; keep the platform's notice intact.
  const confirm = p.getByRole("button", { name: "确定访问", exact: true });
  const product = p.locator("#app .top");
  await product.or(confirm).first().waitFor({ state: "visible" });
  if (await confirm.isVisible()) await confirm.click();
  await product.waitFor({ state: "visible" });
}
try {
  await open(page, base);
  await page.locator(".home-empty").waitFor();
  await page.getByRole("button", { name: "创建旅行", exact: true }).waitFor();
  await page.locator(".home-art img").evaluate((img) => img.decode());
  await shot(page, "01-home-desktop.png");
  await click(page, "创建旅行");
  await page.locator('[data-destination="北京"]').click();
  await page.locator('dialog button[type="submit"]').click();
  await page.locator('dialog input[value="known"]').check();
  await fill(page, "start", "2026-12-05");
  await fill(page, "end", "2026-12-07");
  await page.locator('dialog button[type="submit"]').click();
  await fill(page, "person", "林林");
  await page.locator('dialog button[type="submit"]').click();
  await fill(page, "name", "端到端北京旅行");
  await page.locator('dialog button[type="submit"]').click();
  await page
    .locator("dialog")
    .getByRole("button", { name: "创建旅行", exact: true })
    .click();
  await page
    .getByRole("heading", { name: "你的旅行偏好", exact: true })
    .waitFor();
  await page.locator('dialog [name="pace"][value="适中"]').check();
  await page.locator('dialog button[type="submit"]').click();
  await fill(page, "wish", "北海公园");
  for (let i = 0; i < 3; i++)
    await page.locator('dialog button[type="submit"]').click();
  await save(page);
  await page
    .getByRole("heading", { name: "端到端北京旅行", exact: true })
    .waitFor();
  await click(page, "邀请朋友");
  const inviteURL = await page.locator('dialog [name="url"]').inputValue();
  await click(page, "取消");
  const other = await browser.newContext({
    viewport: { width: 1280, height: 900 },
  });
  const member = await other.newPage();
  member.on("pageerror", (e) => errors.push(e.message));
  await open(member, inviteURL);
  await member.getByRole("heading", { name: "和朋友一起出发" }).waitFor();
  await member
    .locator(".invite-summary")
    .filter({ hasText: "端到端北京旅行" })
    .waitFor();
  await fill(member, "person", "周周");
  await click(member, "加入旅行");
  await member.getByRole("heading", { name: "你的旅行偏好" }).waitFor();
  await member.locator('dialog [name="pace"][value="轻松"]').check();
  await member.locator('dialog button[type="submit"]').click();
  await member.locator('dialog button[type="submit"]').click();
  await fill(member, "limits", "第二天晚出门");
  await member.locator('dialog button[type="submit"]').click();
  await member.locator('dialog button[type="submit"]').click();
  await save(member);
  await member.locator("#suggestion").fill("未发送的想法");
  await click(member, "资料");
  await click(member, "行程");
  assert.equal(
    await member.locator("#suggestion").inputValue(),
    "未发送的想法",
  );
  await member.reload();
  await member.locator("#suggestion").waitFor();
  assert.equal(
    await member.locator("#suggestion").inputValue(),
    "未发送的想法",
  );
  await member.locator("#suggestion").fill("下午少去一站，保留预约");
  await member.locator("#suggest button").click();
  await page.getByRole("button", { name: "资料", exact: true }).click();
  await click(page, "添加资料 / 截图");
  // Optional macOS path: render a self-contained synthetic booking and exercise
  // the actual file input, local OCR and review UI. No external images or APIs.
  if (process.env.TLS_E2E_VISION === "1") {
    const health = await (
      await page.request.get(new URL("/api/health", base).href)
    ).json();
    assert.equal(health.ocr, "apple");
    const png = await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 850;
      canvas.height = 630;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#18304c";
      ctx.font = "36px sans-serif";
      [
        "景点预约",
        "场馆：示例博物馆",
        "日期：2026年12月05日",
        "入场时间：09:20",
        "停止入场：16:00",
      ].forEach((line, i) => ctx.fillText(line, 50, 80 + i * 90));
      return canvas.toDataURL("image/png").split(",")[1];
    });
    await page.locator('dialog [name="file"]').setInputFiles({
      name: "synthetic.png",
      mimeType: "image/png",
      buffer: Buffer.from(png, "base64"),
    });
    await page.locator("#preview img").waitFor();
    const response = page.waitForResponse((r) =>
      r.url().endsWith("/api/extract"),
    );
    await page.locator("dialog #ocr").click();
    assert.equal((await response).status(), 200);
    await page.locator("dialog #ocr:enabled").waitFor();
    for (const [k, v] of Object.entries({
      place: "示例博物馆",
      date: "2026-12-05",
      time: "09:20",
      cutoff: "16:00",
      kind: "预约",
    })) {
      assert.equal(await page.locator(`dialog [name="${k}"]`).inputValue(), v);
    }
    for (const k of ["confirmed", "booked", "shared"]) {
      assert.equal(
        await page.locator(`dialog [name="${k}"]`).isChecked(),
        false,
      );
    }
    console.log(
      "PASS local Vision UI · 5 candidate fields, no automatic consent",
    );
  } else {
    await page
      .locator('dialog [name="file"]')
      .setInputFiles(fileURLToPath(new URL("01-home-desktop.png", out)));
    await page.locator("#preview img").waitFor();
  }
  // An organizer corrects the synthetic candidate and checks the recap below.
  await fill(page, "place", "故宫博物院");
  await page.locator('dialog [name="kind"]').selectOption("预约");
  await fill(page, "date", "2026-12-05");
  await fill(page, "time", "09:00");
  await fill(page, "cutoff", "16:00");
  await fill(page, "source", "端到端演示假设");
  await fill(page, "note", "已确认上午预约，演示用数据");
  await fill(page, "lat", "39.9163");
  await fill(page, "lng", "116.3972");
  await click(page, "下一步：确认");
  assert.match(await page.locator(".material-recap").innerText(), /故宫博物院/);
  assert.match(await page.locator(".material-recap").innerText(), /09:00/);
  await page.locator('dialog [name="booked"]').check();
  await page.locator('dialog [name="confirmed"]').check();
  await save(page);
  await click(page, "添加资料 / 截图");
  await fill(page, "place", "景山公园");
  await page.locator('dialog [name="kind"]').selectOption("官方信息");
  await fill(page, "date", "2026-12-05");
  await fill(page, "time", "16:30");
  await fill(page, "cutoff", "16:00");
  await fill(page, "source", "故意冲突的演示假设");
  await click(page, "下一步：确认");
  await page.locator('dialog [name="confirmed"]').check();
  await save(page);
  await click(page, "AI 生成草稿");
  await save(page);
  await page.getByRole("button", { name: "行程", exact: true }).click();
  await page
    .getByRole("button", { name: "草稿 · 待审核", exact: true })
    .click();
  await click(page, "审核发布");
  await page.getByText("停止入场冲突", { exact: true }).waitFor();
  await click(page, "行程");
  await page.getByRole("button", { name: "审核并发布", exact: true }).waitFor();
  await shot(page, "02-draft-desktop.png");
  await click(page, "编辑草稿");
  await fill(page, "time1", "15:00");
  await fill(page, "note1", "已根据入场提醒提前；仍需核实实际开放时间");
  await page.reload();
  await click(page, "继续编辑");
  assert.equal(
    await page.locator('dialog [name="time1"]').inputValue(),
    "15:00",
  );
  assert.match(await page.locator(".draft-note").innerText(), /恢复/);
  await save(page);
  await click(page, "审核并发布");
  await page.locator('dialog [name="accept"]').check();
  await save(page);
  await page.getByRole("button", { name: "正式版 v1", exact: true }).waitFor();
  await member.bringToFront();
  await member
    .getByRole("button", { name: "正式版 v1", exact: true })
    .waitFor({ timeout: 10000 });
  assert.equal(
    await member
      .getByRole("button", { name: "审核并发布", exact: true })
      .count(),
    0,
  );
  await page.locator(".accepted-risks").waitFor();
  await page.locator(".accepted-risks > summary").click();
  assert.match(await page.locator(".accepted-risks").innerText(), /仍需核实/);
  await page.locator(".accepted-risks > summary").click();
  await click(page, "同行需求");
  const request = page
    .locator(".message")
    .filter({ hasText: "下午少去一站，保留预约" });
  assert.match(await request.innerText(), /待回应/);
  await request.getByRole("button", { name: "带入生成", exact: true }).click();
  assert.equal(
    await page.locator('dialog [name="text"]').inputValue(),
    "下午少去一站，保留预约",
  );
  await click(page, "取消");
  await request.getByRole("button", { name: "回应建议", exact: true }).click();
  await page.locator('dialog [name="status"]').selectOption("待讨论");
  await fill(page, "explanation", "预约先保留，下午景点一起商量");
  await save(page);
  await click(member, "同行需求");
  await member
    .getByText("预约先保留，下午景点一起商量", { exact: true })
    .waitFor();
  assert.equal(
    await member.getByRole("button", { name: "回应建议", exact: true }).count(),
    0,
  );
  await click(member, "行程");
  await click(page, "行程");
  await shot(page, "03-published-desktop.png");
  // The member already submitted this request. Only the organizer can generate.
  await page.bringToFront();
  await click(page, "AI 生成草稿");
  await fill(page, "text", "下午少去一站，保留预约");
  await save(page);
  await member.bringToFront();
  await member
    .getByRole("button", { name: "草稿 · 待审核", exact: true })
    .waitFor();
  await member
    .getByRole("button", { name: "草稿 · 待审核", exact: true })
    .click();
  await member.locator(".changes > summary").click();
  await member.getByText("保留预约：故宫博物院", { exact: true }).waitFor();
  await page
    .getByRole("button", { name: "草稿 · 待审核", exact: true })
    .click();
  await click(page, "审核并发布");
  await page.locator('dialog [name="accept"]').check();
  await save(page);
  await member.bringToFront();
  await member
    .getByRole("button", { name: "正式版 v2", exact: true })
    .waitFor({ timeout: 10000 });
  await click(page, "准备清单");
  await click(page, "添加事项");
  await fill(page, "title", "公共插排");
  await save(page);
  await click(page, "我来负责");
  await click(member, "准备清单");
  await member.getByText("负责人：林林", { exact: true }).waitFor();
  assert.equal(
    await member.getByRole("button", { name: "我来负责", exact: true }).count(),
    0,
  );
  await click(page, "完成");
  await page.locator(".badge").filter({ hasText: "公共 · 完成" }).waitFor();
  assert.equal(
    await page.getByRole("button", { name: "完成", exact: true }).count(),
    0,
  );
  await member.locator(".badge").filter({ hasText: "公共 · 完成" }).waitFor();
  await click(page, "共同账目");
  await click(page, "记一笔");
  await fill(page, "title", "午餐");
  await fill(page, "amount", "100.00");
  await save(page);
  await page.getByRole("heading", { name: "午餐 · ¥100.00" }).waitFor();
  await click(page, "地点分布");
  await page.locator("svg.map").waitFor();
  await page.locator("svg.map a").first().click();
  await page
    .locator("article.stop")
    .filter({ hasText: "故宫博物院" })
    .waitFor();
  await click(page, "版本记录");
  await page
    .getByRole("button", { name: "恢复为新草稿", exact: true })
    .first()
    .click();
  await click(page, "行程");
  await page
    .getByRole("button", { name: "草稿 · 待审核", exact: true })
    .click();
  await page.getByRole("button", { name: "审核并发布", exact: true }).waitFor();
  await page.reload();
  await page.getByRole("button", { name: "正式版 v2", exact: true }).waitFor();
  await click(page, "地点分布");
  await page.locator("svg.map a").first().click();
  assert.match(
    await page.locator('[data-view="published"]').getAttribute("class"),
    /primary/,
  );
  assert.doesNotMatch(
    await page.locator('[data-view="draft"]').getAttribute("class"),
    /primary/,
  );

  // Responsive layout, keyboard feedback, and offline cache notice.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(400);
  assert.equal(await page.locator("header.top").count(), 1);
  await shot(page, "04-mobile.png");
  const firstStop = await page.locator("article.stop").first().boundingBox();
  assert.ok(
    firstStop.y < 620,
    "first itinerary item should appear within mobile first screen",
  );
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    "mobile horizontal overflow",
  );
  await context.setOffline(true);
  await page
    .getByRole("alert")
    .filter({ hasText: "连接已断开" })
    .waitFor({ timeout: 10000 });
  await context.setOffline(false);
  await page
    .getByRole("alert")
    .filter({ hasText: "连接已断开" })
    .waitFor({ state: "hidden", timeout: 10000 });
  await page.setViewportSize({ width: 375, height: 812 });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  assert.deepEqual(errors, [], "browser JS errors");
  await fs.writeFile(
    new URL("e2e.json", out),
    JSON.stringify(
      {
        passed: true,
        base,
        errors,
        mobileFirstStopY: firstStop.y,
        checks: [
          "create",
          "preferences",
          "invite-second-context",
          "member-suggestion",
          "image-upload-confirmation",
          "sdk-generation",
          "review",
          "edit",
          "publish",
          "member-sync",
          "adjust-preserve-booking",
          "republish",
          "claim-sync",
          "aa",
          "map-marker",
          "restore",
          "refresh-persistence",
          "mobile",
          "offline-reconnect",
          "invite-preview",
          "suggestion-recovery",
          "material-confirmation-summary",
          "edit-recovery",
          "published-risk-visibility",
          "individual-response",
          "suggestion-to-generation",
          "map-version-preserved",
          "mobile-first-item",
          "task-completion-feedback",
        ],
      },
      null,
      2,
    ),
  );
  console.log(
    "PASS: 29 browser workflow checks, two isolated member contexts, desktop + mobile.",
  );
  await other.close();
} catch (e) {
  await shot(page, "failure.png");
  console.error(e);
  process.exitCode = 1;
} finally {
  await browser.close();
}
