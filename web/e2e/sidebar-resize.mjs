// The right sidebar and the left column are resizable: drag, keyboard, persistence across reload, the terminal refits,
// no handle on a phone. The left column folds in a narrow window and comes back in a wide one.
// Usage: node e2e/sidebar-resize.mjs URL SCREENSHOT_DIR
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { openTerminal } from "./open-navigation.mjs";

const [url, shots] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
const browser = await chromium.launch({ headless: true });
const result = {};
try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: "block" });
  const page = await context.newPage();
  await page.goto(url);
  const handle = page.getByRole("separator", { name: "Resize sidebar" });
  await handle.waitFor();
  const panel = page.locator(".workspace-panel");
  const widthOf = async () => Math.round((await panel.boundingBox()).width);
  assert.equal(await widthOf(), 384);

  await page.getByRole("button", { name: "Terminal" }).first().click();
  const screen = page.locator(".xterm-screen").first();
  await screen.waitFor();
  await page.waitForTimeout(800); // the first fit settles before the width is measured
  const before = await screen.boundingBox();

  const box = await handle.boundingBox();
  const y = box.y + box.height / 2;
  const x = box.x + box.width / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - 150, y, { steps: 6 });
  assert.equal(await page.evaluate(() => document.documentElement.hasAttribute("data-sidebar-resizing")), true);
  await page.mouse.up();
  const dragged = await widthOf();
  assert.ok(Math.abs(dragged - 534) <= 2, `dragged width ${dragged}`);
  await page.waitForFunction(
    (previous) => document.querySelector(".xterm-screen").getBoundingClientRect().width > previous + 80,
    before.width,
  );
  result.refit = true;

  await handle.focus();
  await page.keyboard.press("Shift+ArrowRight");
  assert.equal(await widthOf(), dragged - 64);
  await page.keyboard.press("Home");
  assert.equal(await widthOf(), 320);
  await page.keyboard.press("End");
  const max = await widthOf();
  assert.ok(max <= 0.7 * 1440 + 1, `max ${max}`);
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowLeft");
  await page.reload();
  await page.getByRole("separator", { name: "Resize sidebar" }).waitFor();
  assert.equal(await widthOf(), 336, "the width survives a reload");
  await page.getByRole("separator", { name: "Resize sidebar" }).dblclick();
  assert.equal(await widthOf(), 384);
  await page.screenshot({ path: join(shots, "sidebar-resize.png") });

  const column = page.getByRole("complementary", { name: "Main" });
  const columnIs = (width) =>
    page.waitForFunction(
      (expected) =>
        Math.abs((document.querySelector('aside[aria-label="Main"]')?.getBoundingClientRect().width ?? 0) - expected) <=
        1,
      width,
      { timeout: 5000 },
    );
  const edge = page.getByRole("separator", { name: "Resize navigation" });
  const left = await column.boundingBox();
  assert.equal(Math.round(left.width), 256);
  await page.mouse.move(left.x + left.width, y);
  await page.mouse.down();
  await page.mouse.move(left.x + left.width + 80, y, { steps: 6 });
  await page.mouse.up();
  await columnIs(336);
  await page.setViewportSize({ width: 900, height: 900 });
  await columnIs(56);
  assert.equal(await edge.count(), 0, "a folded column has no edge to pull");
  await page.setViewportSize({ width: 1440, height: 900 });
  await columnIs(336);
  await page.reload();
  await columnIs(336);
  await edge.focus();
  // As wide as it goes, the chat still stands beside the page.
  await page.keyboard.press("End");
  assert.equal(await page.locator('[data-placement="beside"]').count(), 1);
  await edge.dblclick();
  await columnIs(256);
  result.column = "pulled, folded and back";
  await context.close();

  const phone = await browser.newContext({
    viewport: { width: 375, height: 812 },
    hasTouch: true,
    serviceWorkers: "block",
  });
  const small = await phone.newPage();
  await small.goto(url);
  await openTerminal(small);
  await small.getByRole("region", { name: "Terminal", exact: true }).waitFor();
  assert.equal(await small.getByRole("separator", { name: /^Resize / }).count(), 0);
  result.phone = "no handle";
  await phone.close();
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
