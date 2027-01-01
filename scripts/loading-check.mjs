import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
const base = process.env.TLS_URL || "http://127.0.0.1:8811";
const browser = await chromium.launch({
  headless: true,
  executablePath:
    process.env.TLS_CHROME ||
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
});
const checks = [];
await fs.mkdir("test-results/loading-20261123", { recursive: true });
try {
  for (const [name, fail, message] of [
    ["timeout", () => {}, "等待超过 15 秒"],
    [
      "gateway-html",
      (r) =>
        r.fulfill({
          status: 503,
          contentType: "text/html",
          body: "<h1>Unavailable</h1>",
        }),
      "旅行数据服务暂时不可用",
    ],
    [
      "invalid-json",
      (r) =>
        r.fulfill({
          status: 200,
          contentType: "application/json",
          body: "bad-response",
        }),
      "服务返回了无法读取的内容",
    ],
    ["network", (r) => r.abort("failed"), "暂时无法连接旅行数据服务"],
  ]) {
    const page = await browser.newPage();
    await page.clock.install();
    let failing = true;
    await page.route("**/api/trips", (r) =>
      failing ? fail(r) : r.fulfill({ json: [] }),
    );
    await page.goto(base);
    assert.ok(
      await page.locator(".home-art").isVisible(),
      "homepage remains visible while data loads",
    );
    assert.ok(
      await page
        .getByRole("button", { name: "创建旅行", exact: true })
        .isVisible(),
    );
    if (name === "timeout") {
      await page
        .getByRole("status")
        .filter({ hasText: "正在翻开你的路书" })
        .waitFor();
      await page.clock.runFor(15010);
    }
    await page.getByRole("heading", { name: "暂时无法载入旅行" }).waitFor();
    assert.match(
      await page.getByRole("alert").innerText(),
      new RegExp(message),
    );
    if (name === "timeout")
      await page.screenshot({
        path: "test-results/loading-20261123/timeout.png",
        fullPage: true,
      });
    failing = false;
    await page.getByRole("button", { name: "重新载入", exact: true }).click();
    await page.locator(".home-empty").waitFor();
    checks.push(name + "-retry");
    await page.close();
  }
  const page = await browser.newPage();
  let oldRequest;
  let count = 0;
  await page.route("**/api/trips", (r) => {
    if (++count === 1) oldRequest = r;
    else return r.fulfill({ json: [] });
  });
  await page.goto(base);
  await page
    .getByRole("status")
    .filter({ hasText: "正在翻开你的路书" })
    .waitFor();
  await page.getByRole("button", { name: "我的旅行", exact: true }).click();
  await page.locator(".home-empty").waitFor();
  await oldRequest.fulfill({ status: 503, body: "old failure" });
  await page.waitForTimeout(100);
  assert.equal(
    await page.getByRole("heading", { name: "暂时无法载入旅行" }).count(),
    0,
  );
  assert.equal(
    await page.getByRole("button", { name: "创建旅行", exact: true }).count(),
    1,
  );
  checks.push("stale-home-request-ignored");
  const drafting = await browser.newPage();
  let listRequest;
  await drafting.route("**/api/trips", (r) => {
    listRequest = r;
  });
  await drafting.goto(base);
  await drafting.getByRole("button", { name: "创建旅行", exact: true }).click();
  await drafting.locator('dialog [name="destination"]').fill("苏州");
  await listRequest.fulfill({ json: [] });
  await drafting.locator(".home-empty").waitFor();
  assert.equal(
    await drafting.locator('dialog [name="destination"]').inputValue(),
    "苏州",
  );
  checks.push("slow-list-preserves-create-form");
  await fs.writeFile(
    "test-results/loading-20261123/checks.json",
    JSON.stringify({ passed: true, base, fixtures: true, checks }, null, 2),
  );
  console.log("PASS:", checks.join(", "));
} finally {
  await browser.close();
}
