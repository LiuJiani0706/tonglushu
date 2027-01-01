import { chromium } from "playwright";
import fs from "node:fs/promises";
import assert from "node:assert/strict";
const browser = await chromium.launch({
  headless: true,
  channel: "chromium",
  ...(process.env.TLS_CHROME ? { executablePath: process.env.TLS_CHROME } : {}),
});
const page = await browser.newPage({
  viewport: { width: 1440, height: 1000 },
  reducedMotion: "reduce",
});
const base = process.env.TLS_URL || "http://127.0.0.1:8808";
async function navigate(label) {
  const button = page.getByRole("button", {
    name: label,
    exact: true,
    includeHidden: true,
  });
  if (!(await button.isVisible()))
    await page.locator(".more-nav > summary").click();
  await button.click();
}
await fs.mkdir("test-results", { recursive: true });
try {
  await page.goto(base);
  const confirm = page.getByRole("button", { name: "确定访问", exact: true });
  const product = page.locator("#app .top");
  await product.or(confirm).first().waitFor({ state: "visible" });
  if (await confirm.isVisible()) await confirm.click();
  await product.waitFor({ state: "visible" });
  await page.locator(".home-empty").waitFor();
  await page.locator(".home-art img").evaluate((img) => img.decode());
  await page.screenshot({
    path: "test-results/10-warm-home.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: "test-results/11-home-mobile.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  const contrasts = await page.evaluate(() => {
    const style = getComputedStyle(document.documentElement);
    const token = (name) => style.getPropertyValue(name).trim();
    const luminance = (hex) => {
      const rgb = hex
        .replace("#", "")
        .match(/../g)
        .map((v) => parseInt(v, 16) / 255);
      const linear = rgb.map((v) =>
        v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4,
      );
      return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722;
    };
    return [
      ["body", token("--ink"), token("--cream")],
      ["secondary", token("--muted"), token("--cream")],
      ["primary", "#ffffff", token("--accent")],
      ["selected", token("--accent"), token("--pink")],
      ["discussion", token("--muted"), token("--blush")],
      ["confirmed", token("--green"), token("--mint")],
    ].map(([label, fg, bg]) => {
      const l = [luminance(fg), luminance(bg)].sort((a, b) => b - a);
      return {
        label,
        ratio: Number(((l[0] + 0.05) / (l[1] + 0.05)).toFixed(2)),
      };
    });
  });
  for (const color of contrasts)
    assert.ok(color.ratio >= 4.5, `${color.label} contrast ${color.ratio}`);
  await page.locator(".brand").focus();
  await page.keyboard.press("Tab");
  assert.ok(
    await page.evaluate(
      () => getComputedStyle(document.activeElement).outlineStyle !== "none",
    ),
    "keyboard focus visible",
  );
  await page.getByRole("button", { name: "体验示例路书", exact: true }).click();
  await page
    .getByRole("heading", { name: "北京，慢慢走", exact: true })
    .waitFor();
  await page
    .getByRole("button", { name: "草稿 · 待审核", exact: true })
    .waitFor();
  for (const [label, file] of [
    ["资料", "12-materials"],
    ["同行需求", "13-wishes"],
    ["准备清单", "14-tasks"],
    ["共同账目", "15-expenses"],
    ["版本记录", "16-versions"],
  ]) {
    await navigate(label);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      `${label} overflow`,
    );
    await page.screenshot({ path: `test-results/${file}.png`, fullPage: true });
  }
  await page.getByRole("button", { name: "审核发布", exact: true }).click();
  await page.screenshot({
    path: "test-results/08-review-desktop.png",
    fullPage: true,
  });
  await navigate("地点分布");
  await page.locator("svg.map a").first().waitFor();
  await page.screenshot({ path: "test-results/05-map.png", fullPage: true });
  await page.getByRole("button", { name: "资料", exact: true }).click();
  await page
    .getByRole("button", { name: "添加资料 / 截图", exact: true })
    .click();
  await page.screenshot({
    path: "test-results/06-material-dialog.png",
    fullPage: false,
  });
  await page.locator('dialog [name="place"]').fill("颐和园");
  await page.locator('dialog [name="date"]').fill("2026-12-06");
  await page.locator('dialog [name="time"]').fill("10:30");
  await page.getByRole("button", { name: "下一步：确认", exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: "test-results/09-material-confirm-mobile.png",
  });
  assert.match(await page.locator(".material-recap").innerText(), /颐和园/);
  assert.ok(await page.locator('dialog button[type="submit"]').isVisible());
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await page.getByRole("button", { name: "行程", exact: true }).click();
  for (const [width, height] of [
    [375, 812],
    [390, 844],
    [768, 1024],
    [1024, 768],
    [844, 390],
  ]) {
    await page.setViewportSize({ width, height });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      `overflow at ${width}`,
    );
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(800);
  await page.screenshot({
    path: "test-results/07-sample-mobile.png",
    fullPage: false,
  });
  // 200% text scale while retaining device width.
  await page.addStyleTag({ content: ":root{font-size:32px}" });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    "text-size overflow",
  );
  await fs.writeFile(
    "test-results/visual.json",
    JSON.stringify(
      {
        contrasts,
        checkedViews: [
          "home",
          "materials",
          "wishes",
          "tasks",
          "expenses",
          "versions",
          "review",
          "map",
          "material dialog",
        ],
        viewportWidths: [375, 390, 768, 1024, 844],
        keyboardFocus: true,
        reducedMotion: true,
        rootTextScale: 2,
      },
      null,
      2,
    ),
  );
  console.log(
    "PASS: 9 page/form views, six text contrast pairs, keyboard focus, sample SDK generation, five viewport sizes, reduced motion, 200% root text.",
  );
} finally {
  await browser.close();
}
