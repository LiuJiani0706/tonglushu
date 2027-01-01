import { chromium } from "playwright";
import fs from "node:fs/promises";
import assert from "node:assert/strict";

// An ordinary HTTP origin exercises the same secure-context restriction as LAN
// access. Host mapping stays inside this test browser; no system DNS changes.
const source = new URL(process.env.TLS_URL || "http://127.0.0.1:8811");
const local = ["127.0.0.1", "localhost"].includes(source.hostname);
if (local) source.hostname = "mobile-demo.test";
const out = process.env.TLS_MOBILE_OUT || "test-results/mobile-20261123/local";
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({
  headless: true,
  executablePath:
    process.env.TLS_CHROME ||
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  args: local
    ? [
        "--host-resolver-rules=MAP mobile-demo.test 127.0.0.1",
        "--no-proxy-server",
      ]
    : [],
});
const page = await browser.newPage({
  viewport: { width: 390, height: 844 },
  isMobile: true,
  hasTouch: true,
  deviceScaleFactor: 1,
  reducedMotion: "reduce",
});
const errors = [],
  checks = [];
page.on("pageerror", (e) => errors.push(e.message));
const button = (name) => page.getByRole("button", { name, exact: true });
const input = (name) => page.locator(`dialog [name="${name}"]`);
async function next() {
  await page.locator('dialog button[type="submit"]').click();
  await page.waitForFunction(
    () => !document.querySelector('dialog button[type="submit"]')?.disabled,
  );
}
async function geometry() {
  return page.evaluate(() => {
    const nav = document.querySelector(".tabs").getBoundingClientRect();
    const controls = [
      ...document.querySelectorAll(".tabs > button, .more-nav > summary"),
    ].map((el) => {
      const r = el.getBoundingClientRect();
      return { width: r.width, height: r.height };
    });
    return {
      bottom: nav.bottom,
      width: nav.width,
      height: innerHeight,
      overflow: document.documentElement.scrollWidth > innerWidth,
      controls,
    };
  });
}
try {
  await page.goto(source.href);
  const notice = button("确定访问");
  await page.locator("#app .top").or(notice).first().waitFor();
  if (await notice.isVisible()) await notice.click();
  await button("创建旅行").waitFor();
  const identity = await page.evaluate(() => ({
    secure: isSecureContext,
    native: typeof crypto.randomUUID,
    id: localStorage.tls_identity,
  }));
  assert.match(
    identity.id,
    /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/,
  );
  if (local) {
    assert.equal(identity.secure, false);
    assert.equal(identity.native, "undefined");
    checks.push("ordinary-http-identity-fallback");
  }
  await page.screenshot({ path: out + "/home.png", fullPage: true });
  await button("创建旅行").click();
  const frame = await page.locator("dialog").boundingBox();
  assert.equal(frame.width, 390);
  assert.equal(frame.height, 844);
  assert.equal(frame.y, 0);
  await input("destination").fill("杭州");
  await next();
  await next();
  await input("person").fill("手机测试同行人");
  await next();
  await input("name").fill("手机旅行问答验证");
  await next();
  await next();
  await page
    .getByRole("heading", { name: "你的旅行偏好", exact: true })
    .waitFor();
  await page.screenshot({
    path: out + "/preferences.png",
    animations: "disabled",
  });
  await button("先跳过，直接进入行程").click();
  checks.push("full-screen-create-and-skip");
  await page.locator("#suggestion").fill("希望每天留出休息时间");
  await button("提交建议").click();
  await page.reload();
  await page.locator(".tabs").waitFor();
  const data = await page.evaluate(async () => {
    const r = await fetch(
      (window.TLS_API_BASE || "/api") + "/trips/" + localStorage.tls_trip,
      { headers: { "X-Identity": localStorage.tls_identity } },
    );
    return r.json();
  });
  assert.equal(
    await page.evaluate(() => localStorage.tls_identity),
    identity.id,
  );
  assert.equal(data.members.find((m) => m.id === data.me).preferences, null);
  assert.ok(data.requests.some((r) => r.text === "希望每天留出休息时间"));
  checks.push("identity-and-action-persist-after-reload");
  for (const label of ["资料", "同行需求", "审核发布", "行程"]) {
    await button(label).click();
    assert.equal(
      await page.locator(".paper").getAttribute("data-section"),
      label,
    );
    assert.equal(await page.evaluate(() => scrollY), 0);
  }
  checks.push("four-bottom-destinations-reset-scroll");
  await page.locator(".more-nav > summary").click();
  const menu = await page.locator(".more-nav > div").boundingBox();
  assert.ok(menu.y > 0 && menu.y + menu.height < 772);
  await page.screenshot({ path: out + "/more.png" });
  await button("准备清单").click();
  assert.equal(
    await page.locator(".paper").getAttribute("data-section"),
    "准备清单",
  );
  assert.ok(await page.locator(".more-nav.active").count());
  assert.equal(await page.locator(".more-nav").getAttribute("open"), null);
  checks.push("more-menu-above-navigation");
  for (const [width, height] of [
    [320, 568],
    [375, 812],
    [390, 844],
    [430, 932],
    [844, 390],
    [1440, 1000],
  ]) {
    await page.setViewportSize({ width, height });
    const g = await geometry();
    assert.ok(!g.overflow);
    assert.equal(g.width, Math.min(width, 480));
    assert.ok(Math.abs(g.bottom - g.height) <= 1);
    assert.equal(g.controls.length, 5);
    assert.ok(g.controls.every((c) => c.width >= 44 && c.height >= 44));
    const app = await page.locator("#app").boundingBox();
    assert.equal(app.width, Math.min(width, 480));
  }
  checks.push("six-sizes-safe-navigation-and-phone-frame");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator("footer").scrollIntoViewIfNeeded();
  const footer = await page.locator("footer").boundingBox(),
    nav = await page.locator(".tabs").boundingBox();
  assert.ok(footer.y + footer.height <= nav.y);
  checks.push("bottom-navigation-does-not-cover-content");
  assert.deepEqual(errors, []);
  await fs.writeFile(
    out + "/report.json",
    JSON.stringify(
      {
        passed: true,
        url: source.href,
        checks,
        errors,
        context: identity.secure
          ? "HTTPS browser emulation"
          : "ordinary HTTP via browser host mapping",
        physicalPhoneTested: false,
      },
      null,
      2,
    ),
  );
  console.log(
    `PASS: ${checks.length} mobile checks, six sizes, real create/action/reload; physical phone not tested.`,
  );
} catch (e) {
  await page.screenshot({ path: out + "/failure.png" });
  console.error(e);
  process.exitCode = 1;
} finally {
  await browser.close();
}
