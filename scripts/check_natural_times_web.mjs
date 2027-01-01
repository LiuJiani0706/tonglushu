// The expected schedule comes from the user's wording, not from the API.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";

export async function checkNatural({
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
}) {
  const pair = ["paired", "sentence"].includes(scenario);
  const manual = scenario === "manual";
  const text =
    scenario === "sentence"
      ? {
          390: "景山公园，第二天下午；北海公园，第一天上午",
          375: "第二天去景山公园，下午三点。第一天上午去北海公园",
          430: "第二天去景山公园，下午三点\n第一天上午去北海公园",
        }[width]
      : manual
        ? {
            390: "三月二十一号下午去景山公园",
            375: "第二天，下午三点，去景山公园",
            430: "景山公园，放第二天下午三点",
          }[width]
        : (pair ? "第一天上午去北海公园，" : "") +
          "第二天下午" +
          (width === 390
            ? ""
            : width === 375
              ? pair
                ? "3点"
                : "三点"
              : pair
                ? "３：００"
                : "3点") +
          "去景山公园";
  const first = [
    ...(pair ? [[1, "北海公园", "", "上午"]] : []),
    [2, "景山公园", width === 390 ? "" : "15:00", width === 390 ? "下午" : ""],
  ];
  const second = [...first.slice(0, -1), [2, "景山公园", "16:30", ""]];

  function verifyRows(plan, expected) {
    const actual = plan.items.map((i) => [
      i.day,
      i.place,
      i.time,
      plan.periods?.[i.id] || "",
    ]);
    assert.deepEqual(actual, expected);
  }
  async function timeline(expected) {
    await page.locator('[data-day="all"]').click();
    const cards = page.locator(".itinerary .day .stop");
    await cards.nth(expected.length - 1).waitFor();
    assert.equal(await cards.count(), expected.length);
    for (const [day, place, clock, period] of expected) {
      const section = page.locator(".itinerary .day").filter({
        has: page.getByRole("heading", {
          name: "第 " + day + " 天",
          exact: true,
        }),
      });
      const card = section.locator(".stop").filter({ hasText: place });
      await card.waitFor();
      assert.equal(
        await card.locator(".stop-time").innerText(),
        clock || "待定",
      );
      if (period)
        assert(
          (await card.locator(".stop-period").innerText()).includes(period),
        );
    }
  }
  async function review(selector, expected) {
    const lines = page.locator(selector + " .review-stops li");
    await lines.first().waitFor();
    const heading = await page
      .locator(selector + " .request-review > strong")
      .innerText();
    assert.equal(heading, "本次整理要求");
    assert.equal(await lines.count(), expected.length);
    for (const [index, [day, place, clock, period]] of expected.entries()) {
      const parts = await lines
        .nth(index)
        .locator("span,strong")
        .allTextContents();
      assert.deepEqual(parts, [
        "第 " + day + " 天",
        place,
        clock || period + " · 时间待定",
      ]);
    }
    await event("visible_review", {
      selector,
      heading,
      rows: await lines.allTextContents(),
    });
  }
  async function exportFile(version, expected) {
    const download = page.waitForEvent("download");
    await button("导出正式版 v" + version + " 路书").click();
    const file = await download;
    assert.equal(file.suggestedFilename(), "同路书-v" + version + ".md");
    const dest = path.join(out, "v" + version + ".md");
    await file.saveAs(dest);
    const md = await fs.readFile(dest, "utf8");
    let day;
    const actual = [];
    for (const line of md.split(/\r?\n/)) {
      if (line.startsWith("## "))
        day = Number(line.match(/^## 第 (\d+) 天$/)[1]);
      if (!line.startsWith("- ")) continue;
      const [, time, place, period] = line.match(
        /^- (\d\d:\d\d|时间待定) (.+?)（[^）]+）(?: · (.+))?$/,
      );
      actual.push([day, place, time === "时间待定" ? "" : time, period || ""]);
    }
    assert.deepEqual(actual, expected);
    assert.equal(md, (await state()).published.markdown);
    assert(!md.includes("请求已纳入") && !md.includes("未核实。"));
    await event("download", { version, actual });
  }
  async function publish(version, expected) {
    await timeline(expected);
    assert.equal(await page.locator(".request-review.check-clock").count(), 0);
    await shot("v" + version + "-draft", page.locator(".day").first());
    await button("检查并发布").click();
    await review("#app", expected);
    await shot("v" + version + "-review", page.locator("#app .review-stops"));
    await button("审核并发布").click();
    await review("dialog[open]", expected);
    await shot(
      "v" + version + "-confirm",
      page.locator("dialog[open] .review-stops"),
    );
    if (manual && version === 1) {
      await page.locator("dialog[open] button.close").click();
      const current = await state();
      assert(!current.published && current.draft && current.version === 0);
      await event("cancel-confirmation", { version: current.version });
      await button("审核并发布").click();
      await review("dialog[open]", expected);
    }
    assert.equal((await state()).version, version - 1);
    if (await field("accept").count()) {
      assert(!(await field("accept").isChecked()));
      assert(await page.locator("dialog[open] [type=submit]").isDisabled());
      await field("accept").check();
    }
    await button("发布正式版 v" + version).click();
    await page
      .locator(".heading .version")
      .filter({ hasText: "正式版 v" + version })
      .waitFor();
    await page.reload();
    await page
      .locator(".heading .version")
      .filter({ hasText: "正式版 v" + version })
      .waitFor();
    const saved = await state();
    assert.equal(saved.version, version);
    assert(!saved.draft);
    verifyRows(saved.published, expected);
    verifyRows(saved.history[version - 1], expected);
    await timeline(expected);
    await event("published", { version });
    await shot("v" + version + "-published", page.locator(".day").last());
    await exportFile(version, expected);
  }
  await create();
  if (width === 375) await run("第二天下午三点左右去景山公园", "", "澄清");
  if (width === 430) await run("明天下午去景山公园", "", "第几天");
  const result = await run(text, "");
  verifyRows(result.draft, first);
  if (manual) {
    await timeline(first);
    for (const day of [1, 2]) {
      await button("编辑草稿").click();
      const group = page
        .locator("dialog[open] fieldset")
        .filter({ hasText: "景山公园" });
      await group.locator('[name^="day"]').fill(String(day));
      await next();
      await page.locator("dialog[open]").waitFor({ state: "detached" });
      const s = await state();
      const risk = s.draft.findings.some((f) =>
        f.category.includes("手动安排"),
      );
      assert.equal(risk, day === 1);
      assert.equal(s.version, 0);
      if (day === 1) {
        const warning = page.locator(".request-review.check-clock");
        await warning.waitFor();
        await shot("manual-warning", warning);
      } else verifyRows(s.draft, first);
      await event("manual", { day, risk });
    }
  }
  await publish(1, first);
  await page
    .locator(".stop")
    .filter({ hasText: "景山公园" })
    .getByRole("button", { name: "只调整这站" })
    .click();
  const target = result.draft.items.find((i) => i.place === "景山公园").id;
  const adjusted = await run("改成下午四点半", target);
  verifyRows(adjusted.published, first);
  verifyRows(adjusted.draft, second);
  await button("草稿 · 待审核").click();
  await publish(2, second);
  verifyRows((await state()).history[0], first);
  await button("更多").click();
  await page.locator('[data-tab="版本记录"]').first().click();
  const history = page.locator(".history-item");
  await history.first().waitFor();
  assert.equal(await history.count(), 2);
  for (const [i, expected] of [second, first].entries()) {
    const row = history.nth(i);
    await row.locator("summary").click();
    for (const [day, place, clock, period] of expected) {
      const line = row.locator("details p").filter({ hasText: place }).last();
      const content = await line.innerText();
      assert(
        content.includes("第 " + day + " 天") &&
          content.includes(clock || period),
      );
    }
  }
  await shot("history", history.first());
  await event("history", { versions: 2 });
}
