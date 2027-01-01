// Empty trip. Real UI writes only, read back snapshots for independent checks.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";

export async function checkBeijing({
  page,
  out,
  width,
  create,
  state,
  button,
  field,
  next,
  shot,
  event,
  active = false,
}) {
  const city = active ? process.env.TLS_CITY : "北京";
  const text = active
    ? process.env.TLS_QUERY
    : [
        {
          390: "带爸妈在北京玩两天，喜欢历史和美食，想少走点路，别去长城",
          375: "第二天下午三点去景山公园，另外想拍照逛胡同",
          430: "想看看园林，湖边散散步，不去故宫，每天最多两个景点",
        },
        {
          390: "两日游，想逛历史建筑，尝尝北京小吃。带长辈，不爬山",
          375: "景山公园，放第二天下午3点；其他地方帮我挑",
          430: "故宫我去过了，想沿湖散步看看园林，一天只去一个地方",
        },
        {
          390: "我爱历史，她爱美食，老人想少走路，能帮我们安排两天吗？",
          375: "3月21日下午３：００去景山，想看湖和街景",
          430: "园林和湖景优先，每天两站。故宫不去，其他你选",
        },
      ][Number(process.env.TLS_CASE || 0)][width];
  await create();
  const entry = button("让 AI 推荐" + city + "行程");
  await entry.waitFor();
  await shot("01-start", entry);
  assert.equal((await state()).materials.length, 0);
  await entry.click();
  async function submit(query) {
    await field("text").fill(query);
    if (active) {
      assert.equal(await field("allow_preview").count(), 0);
    } else {
      assert(!(await field("allow_preview").isChecked()));
      const before = (await state()).runs.length;
      await next();
      assert.equal((await state()).runs.length, before);
      await event("no_preview_consent", { runs: before });
      await field("allow_preview").check();
    }
    await shot("02-request", field("text"));
    const pending = page.waitForResponse(
      (r) =>
        r.url().endsWith("/action") &&
        r.request().postDataJSON().op === "generate",
    );
    await next();
    const response = await pending;
    assert.equal(response.status(), 200);
    const id = (await response.json()).run_id;
    for (let i = 0; i < 850; i++) {
      const s = await state();
      const r = s.runs.at(-1);
      assert.equal(r.id, id);
      if (r.status === "running") {
        await page.waitForTimeout(300);
        continue;
      }
      await event("request", {
        id,
        query,
        mode: r.mode,
        planner: r.planner,
        status: r.status,
        error: r.error,
        trace: r.trace,
        ranking: r.discovery?.ranked,
      });
      assert.equal(r.strategy, city === "北京" ? "beijing" : "city");
      assert.equal(r.planner, "jiuwenswarm");
      assert.equal(r.mode, "real");
      return { s, r };
    }
    throw Error("No response");
  }
  if (width === 375) {
    const first = await submit("给我排三天，想看园林");
    assert.equal(first.r.status, "failed");
    assert.match(first.r.error, /天数/);
    assert(!first.s.draft);
    await button("修改要求并重试").click();
    assert.equal(await field("text").inputValue(), first.r.request);
    await event("retry");
  }
  const { s, r } = await submit(text);
  assert.equal(r.status, "succeeded", r.error);
  assert(!s.published && s.draft && s.version === 0);
  const steps = r.trace
    .filter((e) => e.status === "succeeded")
    .map((e) => e.step);
  for (const step of [
    "jiuwenswarm",
    "planner",
    "auditor",
    "inspect_schedule",
    city === "北京" ? "beijing_catalog" : "city_catalog",
  ])
    assert(steps.includes(step));
  const { items, ideas } = s.draft;
  assert.deepEqual([...new Set(items.map((i) => i.day))], [1, 2]);
  assert.equal(new Set(items.map((i) => i.place)).size, items.length);
  assert(
    items.every(
      (i) =>
        i.status === "候选" &&
        ideas[i.id]?.status === (active ? "已启用" : "待审核") &&
        ideas[i.id].sources.length,
    ),
  );
  const codes = items.map((i) => ideas[i.id].code);
  if (active) {
    assert(
      items.every((i) => ideas[i.id].city === city && ideas[i.id].seed_id),
    );
    assert(!codes.includes(process.env.TLS_EXCLUDE));
    const wanted = process.env.TLS_EXPECT;
    if (wanted)
      assert(
        codes.includes(wanted) ||
          Object.values(ideas).some((ref) =>
            ref.food_tip?.id.endsWith("-" + wanted),
          ),
      );
    if (Number(process.env.TLS_CASE) === 1)
      assert(
        items.some(
          (i) =>
            ideas[i.id].code === wanted && i.day === 2 && i.time === "15:00",
        ),
      );
    if (Number(process.env.TLS_CASE) === 2)
      assert(
        items.length === 2 &&
          items.every(
            (i) => !ideas[i.id].food_tip && !ideas[i.id].code.startsWith("F"),
          ),
      );
  } else if (width === 390) {
    assert(codes.some((c) => c.startsWith("F")));
    assert(codes.some((c) => ["P01", "P04", "P05", "P08", "P09"].includes(c)));
    assert(!codes.some((c) => ["P12", "P11", "P02"].includes(c)));
  }
  if (!active && width === 375)
    assert(
      items.some(
        (i) => i.place === "景山公园" && i.day === 2 && i.time === "15:00",
      ),
    );
  if (!active && width === 430) {
    assert(!codes.includes("P01"));
    assert(codes.some((c) => ["P03", "P06", "P11"].includes(c)));
    for (const d of [1, 2])
      assert(
        items.filter((i) => i.day === d).length <=
          (text.includes("一天只去一个") ? 1 : 2),
      );
  }
  await page.locator('[data-day="all"]').click();
  const sources = page.locator(".catalog-note");
  if (active && text.includes("夜景")) {
    const night = items.find((i) => i.place === "外滩");
    assert.equal(ideas[night.id].slot, "晚上");
    assert.equal(items.filter((i) => i.day === night.day).at(-1).id, night.id);
    await page
      .locator(".stop-period")
      .filter({ hasText: "建议晚上" })
      .first()
      .waitFor();
  }
  await sources.first().waitFor();
  assert.equal(await sources.count(), items.length);
  await sources.first().locator("summary").click();
  if (active) {
    const label = await sources.first().innerText();
    assert(
      label.includes(city + "资料库") &&
        label.includes(ideas[items[0].id].seed_id),
    );
    assert(!label.includes("待审核"));
    const food = ideas[items[0].id].food_tip;
    if (food) assert(label.includes(food.place) && label.includes("门店待选"));
  } else assert.match(await sources.first().innerText(), /待审核/);
  assert.match(
    await sources.first().locator("a").first().getAttribute("href"),
    /^https:\/\//,
  );
  await shot("03-sources", sources.first());
  if (width === 390) {
    await button("编辑草稿").click();
    const note = "带上水，留时间休息";
    await field("note0").fill(note);
    await next();
    await page.locator("dialog[open]").waitFor({ state: "detached" });
    const after = await state();
    assert.notEqual(after.draft.id, s.draft.id);
    assert.deepEqual(after.draft.ideas, ideas);
    assert(!after.published);
    items[0].note = note;
    assert.deepEqual(after.draft.items, items);
    await event("saved_note", { kept_ideas: true });
  }
  await button("检查并发布").click();
  async function review(sel) {
    const lines = page.locator(sel + " .review-stops li");
    await lines.first().waitFor();
    assert.equal(await lines.count(), items.length);
    assert.match(
      await page.locator(sel + " .request-review").innerText(),
      active ? /项目资料/ : /试用资料尚待审核/,
    );
    for (const i of items) {
      const row = lines.filter({ hasText: i.place });
      const line = await row.innerText();
      const slot = ideas[i.id].slot;
      if (slot) assert(line.includes("建议" + slot));
      assert(
        line.includes("第 " + i.day + " 天") &&
          line.includes(i.time || "时间待定"),
      );
    }
    await event("review", { sel, rows: await lines.allTextContents() });
    await shot(sel === "#app" ? "04-review" : "05-confirm", lines.first());
  }
  await review("#app");
  await button("审核并发布").click();
  await review("dialog[open]");
  if (width === 430) {
    await page.locator("dialog[open] button.close").click();
    assert.equal((await state()).version, 0);
    await button("审核并发布").click();
    await review("dialog[open]");
  }
  assert(await page.locator("dialog[open] [type=submit]").isDisabled());
  await field("accept").check();
  await button("发布正式版 v1").click();
  const download = button("导出正式版 v1 路书");
  await download.waitFor();
  await page.reload();
  await download.waitFor();
  const saved = await state();
  assert.equal(saved.version, 1);
  assert.equal(saved.history.length, 1);
  assert.deepEqual(saved.published.items, items);
  assert.deepEqual(saved.published.ideas, ideas);
  const waiting = page.waitForEvent("download");
  await download.click();
  const dest = path.join(out, "v1.md");
  await (await waiting).saveAs(dest);
  const md = await fs.readFile(dest, "utf8");
  assert.equal(md, saved.published.markdown);
  if (width === 390) assert(md.includes("带上水，留时间休息"));
  if (active) assert(md.includes(city + "资料库") && !md.includes("待审核"));
  else assert.match(md, /尚待审核/);
  for (const i of items) {
    const section = md.split("## 第 " + i.day + " 天\n")[1].split("## 第 ")[0];
    if (ideas[i.id].slot) assert(section.includes("建议" + ideas[i.id].slot));
    assert(
      section.includes(
        "- " + (i.time || "时间待定") + " " + i.place + "（候选）",
      ),
    );
    assert(section.includes(ideas[i.id].sources[0]));
    if (active) {
      assert(section.includes(ideas[i.id].seed_id));
      const tip = ideas[i.id].food_tip;
      if (tip)
        assert(section.includes(tip.id) && section.includes(tip.sources[0]));
    }
  }
  await event("download", { codes, version: saved.version });
  await shot("06-published", download);
}
