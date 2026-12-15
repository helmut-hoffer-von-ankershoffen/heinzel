// A plugin view paints, ticks and shows its data while its stylesheet is still loading, then takes the sheet's styles
// once it arrives (kmc9s: React's `<link precedence>` held the commit and froze the page). Chromium, desktop and phone.
// Optional argument: a directory for one screenshot per width.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const [shots] = process.argv.slice(2);
if (shots) mkdirSync(shots, { recursive: true });
const VIEWPORTS = [
  { name: "desktop", viewport: { width: 1280, height: 800 } },
  { name: "phone", viewport: { width: 375, height: 760 }, isMobile: true, hasTouch: true },
];
const SHEET = ".fixture-styled { outline: 3px solid rgb(255, 0, 0); }";

const server = await journeyServer("plugin-view-style");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const results = [];
const browser = await chromium.launch();
try {
  for (const { name, ...options } of VIEWPORTS) {
    const page = await browser.newPage(options);
    let releaseSheet;
    const sheetHeld = new Promise((resolve) => {
      releaseSheet = resolve;
    });
    let releaseData;
    const dataHeld = new Promise((resolve) => {
      releaseData = resolve;
    });
    let sheetRequests = 0;
    await page.route("**/plugin-assets/fixture/view/digest/style.css", async (route) => {
      sheetRequests += 1;
      await sheetHeld;
      await route.fulfill({ contentType: "text/css", body: SHEET });
    });
    await page.route("**/api/fixture/zones", async (route) => {
      await dataHeld;
      await route.fulfill({ json: ["Europe/Berlin", "America/New_York"] });
    });
    await page.goto(`http://127.0.0.1:${address.port}/e2e/plugin-view-style.html`);
    const view = page.getByRole("region", { name: "Styled view" });
    // The view opens before its data and before its sheet, and is on screen at once.
    await view.getByText("Waiting for zones").waitFor({ timeout: 10_000 });
    releaseData();
    await view.getByText("Zones: Europe/Berlin, America/New_York").waitFor({ timeout: 10_000 });
    // The page stays alive while the sheet is pending: the view keeps ticking and the main thread answers.
    const before = Number(await view.getAttribute("data-ticks"));
    await page.waitForFunction(
      (count) => Number(document.querySelector(".fixture-styled")?.getAttribute("data-ticks")) >= count + 5,
      before,
      { timeout: 10_000 },
    );
    assert.equal(sheetRequests, 1, `${name}: the sheet is asked once`);
    assert.equal(await view.evaluate((element) => getComputedStyle(element).outlineStyle), "none");
    releaseSheet();
    await page.waitForFunction(
      () => getComputedStyle(document.querySelector(".fixture-styled")).outlineColor === "rgb(255, 0, 0)",
      undefined,
      { timeout: 10_000 },
    );
    assert.equal(await page.locator('link[rel="stylesheet"][href$="digest/style.css"]').count(), 1);
    if (shots) await page.screenshot({ path: `${shots}/plugin-view-style-${name}.png` });
    results.push({ viewport: name, painted: true });
    await page.close();
  }
} finally {
  await browser.close();
  await server.close();
}
console.log(JSON.stringify(results));
