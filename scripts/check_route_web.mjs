import fs from "node:fs/promises";
import assert from "node:assert/strict";
import path from "node:path";

export async function checkRoute({
  page,
  out,
  create,
  state,
  button,
  field,
  next,
  shot,
  event,
}) {
  const city = process.env.TLS_CITY,
    query = process.env.TLS_QUERY;
  const mode = process.env.TLS_EXPECT;
  const variant = process.env.TLS_VARIANT;
  await create();
  await button("让 AI 推荐" + city + "行程").click();
  await field("text").fill(query);
  if (variant === "switch") await field("route_mode").selectOption("foot");
  await shot("01-query", field("route_mode"));
  const posted = page.waitForResponse(
    (r) =>
      r.url().endsWith("/action") &&
      r.request().postDataJSON().op === "generate",
  );
  await next();
  const response = await posted;
  assert.equal(response.status(), 200);
  const rid = (await response.json()).run_id;
  let draft;
  for (let tries = 0; tries < 800; tries++) {
    const s = await state();
    const r = s.runs.at(-1);
    assert.equal(r.id, rid);
    if (r.status === "running") {
      await page.waitForTimeout(300);
      continue;
    }
    await event("request", {
      query,
      city,
      id: rid,
      status: r.status,
      error: r.error,
      planner: r.planner,
      mode: r.mode,
      trace: r.trace,
      ranking: r.discovery?.ranked,
    });
    assert.equal(r.status, "succeeded", r.error);
    assert.equal(r.mode, "real");
    assert.equal(r.planner, "jiuwenswarm");
    for (const step of [
      "planner",
      "inspect_schedule",
      "auditor",
      "jiuwenswarm",
    ])
      assert(r.trace.some((e) => e.step === step && e.status === "succeeded"));
    draft = s.draft;
    break;
  }
  assert(draft && draft.routing.mode === mode);
  const leg = page.locator(".route-leg").first();
  await leg.waitFor();
  const match = (row, edge) => {
    if (edge.reason) assert(row.includes(edge.reason));
    else
      assert(
        row.includes(edge.meters + " 米") &&
          row.includes(edge.minutes + " 分钟"),
        row,
      );
  };
  async function check(p, step) {
    const labels = await page.locator(".stop-info h3").allTextContents();
    assert.equal(labels.length, p.items.length);
    assert.equal(
      await page.locator(".route-leg").count(),
      Object.keys(p.routing.legs).length,
    );
    let num = 0;
    for (const [j, item] of p.items.entries()) {
      assert(labels[j].includes(item.place));
      const edge = p.routing.legs[item.id];
      if (edge) {
        assert.equal(edge.from_id, p.items[j - 1].id);
        match(await page.locator(".route-leg").nth(num++).innerText(), edge);
      }
    }
    await event(step, {
      mode: p.routing.mode,
      items: p.items.map((i) => [i.id, i.place, i.time]),
      routing: p.routing,
    });
  }
  await check(draft, "generated");
  if (await leg.locator("summary").count())
    await leg.locator("summary").click();
  await shot("02-routes", leg);
  if (variant === "switch" || variant === "move") {
    await button("编辑草稿").click();
    const old = draft;
    if (variant === "switch") {
      await field("route_mode").selectOption("car");
    } else {
      const move = button("上移" + old.items[1].place);
      await move.click();
      assert.equal(
        await page
          .locator("dialog[open] [data-stop-index]")
          .first()
          .getAttribute("data-stop-index"),
        "1",
      );
    }
    await shot("03-edit", field("route_mode"));
    await next();
    await page.locator("dialog[open]").waitFor({ state: "detached" });
    draft = (await state()).draft;
    assert.notEqual(draft.id, old.id);
    if (variant === "switch") {
      assert.equal(draft.routing.mode, "car");
      assert.deepEqual(draft.items, old.items);
      assert.notDeepEqual(draft.routing.legs, old.routing.legs);
    } else {
      assert.equal(draft.items[0].id, old.items[1].id);
      assert.equal(draft.items[1].id, old.items[0].id);
    }
    await check(draft, "changed");
    await shot("04-recalculated", leg);
  }
  if (variant === "clock") {
    assert.deepEqual(
      draft.items.map((i) => i.time),
      ["09:00", "10:00"],
    );
    assert(draft.findings.some((f) => f.category === "交通时间不足"));
    assert(
      (await page.locator(".route-warning").first().innerText()).includes(
        "124 分钟",
      ),
    );
  }
  if (variant === "ferry") {
    const destinations = draft.items.slice(1);
    const idx = destinations.findIndex((i) => i.place === "三潭印月");
    assert(idx >= 0);
    assert(
      (await page.locator(".route-leg").nth(idx).innerText()).includes("乘船"),
    );
    assert((await page.locator(".route-day").innerText()).includes("待核"));
    assert.equal(draft.routing.legs[destinations[idx].id].minutes, undefined);
  }
  await button("检查并发布").click();
  async function review(sel) {
    const lines = page.locator(sel + " .review-stops li");
    await lines.first().waitFor();
    assert.equal(await lines.count(), draft.items.length);
    for (const [j, item] of draft.items.entries()) {
      const row = await lines.nth(j).innerText();
      assert(row.includes(item.place));
      if (j) match(row, draft.routing.legs[item.id]);
    }
    await event("review", { sel, rows: await lines.allTextContents() });
    await shot(sel === "#app" ? "05-review" : "06-confirm", lines.first());
  }
  await review("#app");
  await button("审核并发布").click();
  await review("dialog[open]");
  assert(await page.locator("dialog[open] [type=submit]").isDisabled());
  await field("accept").check();
  await button("发布正式版 v1").click();
  const download = button("导出正式版 v1 路书");
  await download.waitFor();
  await page.reload();
  await download.waitFor();
  const s = await state();
  assert.equal(s.version, 1);
  assert.equal(s.history.length, 1);
  assert.deepEqual(s.published.routing, draft.routing);
  await check(s.published, "published");
  const waiting = page.waitForEvent("download");
  await download.click();
  const dest = path.join(out, "v1.md");
  await (await waiting).saveAs(dest);
  const md = await fs.readFile(dest, "utf8");
  assert.equal(md, s.published.markdown);
  if (variant === "clock") {
    assert(md.includes("交通时间不足") && md.includes("124 分钟"));
    assert(
      (await page.locator(".route-warning").first().innerText()).includes(
        "124 分钟",
      ),
    );
  }
  for (const [j, item] of draft.items.entries()) {
    if (j) match(md.split("\n- ")[j + 1], draft.routing.legs[item.id]);
  }
  await event("download", { version: 1 });
  await shot("07-published", leg);
}
