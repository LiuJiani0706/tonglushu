import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
const [host, trip, out, width, query, ...blocked] = process.argv.slice(2);
assert.match(host, /^http:\/\/127\.0\.0\.1:\d+$/);
const browser = await chromium.launch({
  executablePath: process.env.TLS_CHROME || undefined,
  headless: true,
});
const errors = [];
const requests = [];
const p = await browser.newPage({
  viewport: { width: Number(width), height: 844 },
  isMobile: true,
  hasTouch: true,
  reducedMotion: "reduce",
});
p.setDefaultTimeout(16000);
p.on("pageerror", (err) => errors.push(err.name));
p.on("response", (response) => {
  if (response.url().endsWith("/action")) requests.push(response.status());
});
await p.route("**/*", (route) =>
  new URL(route.request().url()).origin === host
    ? route.continue()
    : route.abort(),
);
await p.addInitScript((id) => {
  localStorage.tls_identity = "a".repeat(32);
  localStorage.tls_trip = id;
}, trip);
const button = (name) => p.getByRole("button", { name, exact: true });
const field = (n) => p.locator('dialog[open] [name="' + n + '"]');
const submit = () => button("生成调整草稿").click();
const state = () =>
  p.evaluate(async () => {
    const resp = await fetch("/api/trips/" + localStorage.tls_trip, {
      headers: { "X-Identity": localStorage.tls_identity },
    });
    if (!resp.ok) throw Error("Read " + resp.status);
    return resp.json();
  });
const shot = (name) =>
  p.screenshot({ path: path.join(out, name + ".png"), animations: "disabled" });
try {
  await p.goto(host);
  await button("AI 调整后续").click();
  const original = await state();
  assert.equal(original.version, 1);
  const id = original.published.items.find((i) => i.place === "景山公园").id;
  await field("target_item_id").selectOption(id);
  const error = p.locator("dialog[open] .form-error");
  for (const bad of blocked) {
    await field("text").fill(bad);
    await submit();
    await error.waitFor();
    assert.match(await error.innerText(), /核对起点/);
    assert.deepEqual(await state(), original);
  }
  assert.deepEqual(requests, []);
  await shot("01-local");
  for (const bad of ["颐和园不去了", "请把颐和园往后挪30分钟"]) {
    await field("text").fill(bad);
    const rejected = p.waitForResponse(
      (r) => r.url().endsWith("/action") && r.status() === 409,
    );
    await submit();
    await rejected;
    await p.getByText(/文字中的地点或序号和所选起点/).waitFor();
    assert.equal(await field("text").inputValue(), bad);
    assert.deepEqual(await state(), original);
  }
  assert.deepEqual(requests, [409, 409]);
  await shot("02-server");
  await field("text").fill(query);
  await submit();
  await p.locator("dialog[open]").waitFor({ state: "detached" });
  await button("查看改动").click({ timeout: 240000 });
  const s = await state();
  const r = s.runs.at(-1);
  assert.equal(r.status, "succeeded", r.error);
  assert.equal(r.mode, "real");
  assert.equal(r.planner, "jiuwenswarm");
  assert.equal(s.draft.run_id, r.id);
  assert.deepEqual(s.published, original.published);
  assert.deepEqual(
    s.draft.items.map((i) => i.time),
    ["09:00", "13:00", "13:59", "18:00"],
  );
  await button("检查并发布").click();
  await button("审核并发布").waitFor();
  await shot("03-review");
  await button("审核并发布").click();
  if (await field("accept").count()) await field("accept").check();
  await button("发布正式版 v2").click();
  const link = button("导出正式版 v2 路书");
  await link.waitFor();
  await p.reload();
  await link.waitFor();
  const final = await state();
  assert.deepEqual(final.published.items, s.draft.items);
  assert.deepEqual(final.history[0], original.published);
  const received = p.waitForEvent("download");
  await link.click();
  const filename = path.join(out, "v2.md");
  await (await received).saveAs(filename);
  const md = await fs.readFile(filename, "utf8");
  assert.equal(final.published.markdown, md);
  for (const label of [
    "09:00 故宫博物院",
    "13:00 景山公园",
    "13:59 北海公园",
    "18:00 晚餐",
  ])
    assert(md.includes(label));
  assert.deepEqual(requests, [409, 409, 200, 200]);
  assert.deepEqual(errors, []);
  await fs.writeFile(
    path.join(out, "result.json"),
    JSON.stringify(
      {
        width,
        query,
        blocked,
        requests,
        errors,
        run: r.id,
        trace: r.trace,
        version: final.version,
      },
      null,
      2,
    ),
  );
} catch (e) {
  await shot("diagnostic");
  console.log((await p.locator("body").innerText()).slice(-450));
  throw e;
} finally {
  await browser.close();
}
