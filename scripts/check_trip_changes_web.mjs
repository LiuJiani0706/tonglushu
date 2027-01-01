import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
const [url, trip, dir, width, variant] = process.argv.slice(2);
assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/);
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.TLS_CHROME || undefined,
});
const errors = [];
async function user(tag) {
  const page = await browser.newPage({
    viewport: { width: Number(width), height: 844 },
    isMobile: true,
    hasTouch: true,
    timezoneId: "Asia/Shanghai",
    reducedMotion: "reduce",
  });
  await page.route("**/*", (r) =>
    new URL(r.request().url()).origin === url ? r.continue() : r.abort(),
  );
  await page.addInitScript(
    ([v, tag]) => {
      localStorage.tls_identity = tag.repeat(32);
      localStorage.tls_trip = v;
    },
    [trip, tag],
  );
  page.on("pageerror", (e) => errors.push(e.name));
  page.setDefaultTimeout(10000);
  await page.goto(url);
  await page.locator(".itinerary").waitFor();
  return page;
}
const state = (p) =>
  p.evaluate(async () => {
    const r = await fetch("/api/trips/" + localStorage.tls_trip, {
      headers: { "X-Identity": localStorage.tls_identity },
    });
    if (!r.ok) throw Error("Read " + r.status);
    return r.json();
  });
let p;
const dialog = () => p.locator("dialog[open]");
const field = (n) => dialog().locator('[name="' + n + '"]');
const submit = () => dialog().locator("button[type=submit]").click();
const button = (name, page = p) =>
  page.getByRole("button", { name, exact: true });
async function shot(name, page = p) {
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  );
  await page.screenshot({
    path: path.join(dir, name + ".png"),
    animations: "disabled",
  });
}
try {
  p = await user("a");
  const other = await user("b");
  assert.equal(await button("预约已变更", other).count(), 0);
  const original = await state(p);
  const [x, y, z, end] = original.published.items;
  await button("预约已变更").first().click();
  if (variant === "cancel") await field("change").selectOption("cancel");
  else {
    if (variant === "day") await field("date").fill("2031-04-05");
    await field("time").fill("10:00");
  }
  await field("basis").fill(
    variant === "cancel" ? "已核实退订通知" : "已核对最新票面",
  );
  await submit();
  assert.equal((await state(p)).draft, null);
  await field("confirmed").check();
  await shot("01-confirm");
  await submit();
  await dialog().waitFor({ state: "detached" });
  await button("检查并发布").waitFor();
  let s = await state(p);
  assert(
    s.pending_booking && s.published.version === 1 && s.draft.mode === "manual",
  );
  await other.reload();
  await other.locator(".itinerary").waitFor();
  assert(
    (await other.locator(".itinerary").innerText()).includes("原预约已失效"),
  );
  assert.equal(await button("导出正式版 v1 路书", other).count(), 0);
  await shot("02-member", other);
  let text = "";
  if (variant !== "cancel") {
    text =
      variant === "move"
        ? "按新预约顺延后面的行程，晚餐别动"
        : "路上堵车了，往后推半小时，晚餐不动";
    await button("AI 调整后续").click();
    await field("target_item_id").selectOption(
      variant === "move" ? x.id : y.id,
    );
    await field("text").fill(text);
    await shot("03-ai");
    await submit();
    await dialog().waitFor({ state: "detached" });
    const deadline = Date.now() + 240000;
    do {
      s = await state(p);
      if (
        s.runs.at(-1)?.strategy === "dynamic" &&
        s.runs.at(-1).status !== "running"
      )
        break;
      await new Promise((resolve) => setTimeout(resolve, 300));
    } while (Date.now() < deadline);
    const r = s.runs.at(-1);
    assert.equal(r.status, "succeeded", r.error);
    assert.equal(r.mode, "real");
    assert.equal(r.planner, "jiuwenswarm");
    for (const step of [
      "dynamic",
      "jiuwenswarm",
      "planner",
      "inspect_schedule",
      "auditor",
    ])
      assert(r.trace.some((e) => e.step === step && e.status === "succeeded"));
    assert.equal(s.draft.items[1].time, variant === "move" ? "13:04" : "13:00");
    assert.equal(s.draft.items[2].time, variant === "move" ? "14:03" : "13:59");
    assert.equal(s.draft.items[0].day, variant === "move" ? 1 : 2);
    await p
      .getByText("动态调整 · 请核对", { exact: true })
      .first()
      .waitFor({ timeout: 15000 });
  } else assert(!s.draft.items.some((i) => i.id === x.id));
  assert.deepEqual(s.draft.items.at(-1), end);
  await button("检查并发布").click();
  await button("审核并发布").waitFor();
  await shot("04-review");
  await button("审核并发布").click();
  if (await field("accept").count()) await field("accept").check();
  await button("发布正式版 v2").click();
  const link = button("导出正式版 v2 路书");
  await link.waitFor();
  await p.reload();
  await link.waitFor();
  await button("导出正式版 v2 路书", other).waitFor({ timeout: 16000 });
  const owner = await state(p),
    member = await state(other);
  assert.deepEqual(owner.published, member.published);
  assert.deepEqual(owner.history[0], original.published);
  assert.deepEqual(owner.published.items, s.draft.items);
  const waiting = p.waitForEvent("download");
  await link.click();
  const file = path.join(dir, "v2.md");
  await (await waiting).saveAs(file);
  const md = await fs.readFile(file, "utf8");
  assert.equal(md, member.published.markdown);
  assert(md.includes("预约变更") && md.includes("18:00 晚餐"));
  assert.deepEqual(errors, []);
  await shot("05-published");
  const r = owner.runs.at(-1);
  await fs.writeFile(
    path.join(dir, "verified.json"),
    JSON.stringify(
      {
        variant,
        width,
        text,
        run: r.id,
        trace: r.trace,
        items: owner.published.items,
        version: member.version,
        errors,
      },
      null,
      2,
    ),
  );
} catch (e) {
  if (p) {
    await p.screenshot({ path: path.join(dir, "diagnostic.png") });
    console.log((await p.locator("body").innerText()).slice(-520));
  }
  throw e;
} finally {
  await browser.close();
}
