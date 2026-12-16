// The Doctor page's process activity section (ADR 0184) in real Chromium and WebKit, on a desktop and a phone, light
// and dark: the verdict leads, the window switch asks for 60, 300 and 3600 seconds and every choice is a 44 px touch
// target, the share bar and the heads bar are named images with their words in a legend, the states (several
// processes, warming up, sampling off, no process, error) are said in words, nothing overflows and axe finds nothing.
// Arguments: a JSON file of `[{name, answers: {"60", "300", "3600"}, status?}]` made by the Python side from the real
// `overview`, and optionally a directory for one screenshot per case.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [fixtureFile, shots] = process.argv.slice(2);
assert.ok(fixtureFile, "usage: activity-doctor.mjs SCENARIOS_JSON [SCREENSHOT_DIR]");
const scenarios = JSON.parse(readFileSync(fixtureFile, "utf8"));
if (shots) mkdirSync(shots, { recursive: true });
const DOCTOR = { status: "up", checks: { system: [{ name: "tick", status: "up", detail: "fine", fix: "" }] } };
const MODES = ["light", "dark"];
const VIEWPORTS = [
  ["desktop", { width: 1280, height: 900 }, false],
  ["phone", { width: 375, height: 800 }, true],
];

const server = await journeyServer("activity-doctor");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const results = [];
try {
  for (const [engineName, engine] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const browser = await engine.launch();
    try {
      for (const [viewName, viewport, phone] of VIEWPORTS) {
        for (const mode of MODES) {
          for (const scenario of scenarios) {
            const where = `${engineName} ${viewName} ${mode} ${scenario.name}`;
            const page = await browser.newPage({ viewport, isMobile: phone, hasTouch: phone });
            const pageErrors = [];
            const asked = [];
            page.on("pageerror", (error) => pageErrors.push(String(error)));
            await page.route(
              (url) => url.pathname.startsWith("/api/"),
              (route) => {
                const url = new URL(route.request().url());
                if (url.pathname === "/api/system/doctor") return route.fulfill({ json: DOCTOR });
                if (url.pathname === "/api/system/doctor/activity") {
                  const window = url.searchParams.get("window") ?? "300";
                  asked.push(window);
                  if (scenario.status) return route.fulfill({ status: scenario.status, json: { error: "unreadable" } });
                  return route.fulfill({ json: scenario.answers[window] });
                }
                return route.fulfill({ status: 404, json: { error: "not in this fixture" } });
              },
            );
            await page.goto(`http://127.0.0.1:${address.port}/e2e/activity-doctor.html?mode=${mode}`);
            const section = page.locator("[data-process-activity]");
            await section.getByRole("heading", { name: "Process activity" }).waitFor();
            if (scenario.status) {
              await section.getByRole("alert").waitFor();
            } else {
              const lead = (seconds) => scenario.answers[seconds].verdict.slice(0, 40);
              await section.getByText(lead("300"), { exact: false }).first().waitFor();
              const group = section.getByRole("group", { name: "Time span" });
              const labels = group.locator("label");
              assert.equal(await labels.count(), 3, `${where}: three window choices`);
              for (let i = 0; i < 3; i++) {
                const box = await labels.nth(i).boundingBox();
                assert.ok(box && box.height >= 44 && box.width >= 44, `${where}: choice ${i} is a touch target`);
              }
              assert.ok(await group.getByRole("radio", { name: "5 min" }).isChecked(), `${where}: 5 min starts`);
              for (const [name, seconds] of [
                ["1 min", "60"],
                ["1 hour", "3600"],
                ["5 min", "300"],
              ]) {
                // Wait for the answer to this window's request, not for its words: "Sampling is off for ..." reads the
                // same for every window, so the words are on screen before the click asks for anything. A window
                // asked before (300 at the start) may come from the app's cache: then no new request is due.
                const answered = asked.includes(seconds)
                  ? null
                  : page.waitForResponse((response) => {
                      const url = new URL(response.url());
                      return (
                        url.pathname === "/api/system/doctor/activity" &&
                        (url.searchParams.get("window") ?? "300") === seconds
                      );
                    });
                await group.getByText(name, { exact: true }).click();
                await answered;
                await section.getByText(lead(seconds), { exact: false }).first().waitFor();
                assert.ok(await group.getByRole("radio", { name }).isChecked(), `${where}: ${name} is chosen`);
                assert.ok(asked.includes(seconds), `${where}: the window ${seconds} was asked for`);
              }
              if (scenario.bars) {
                const bar = section.locator("[data-share-bar] [role=img]").first();
                assert.ok(((await bar.getAttribute("aria-label")) ?? "").length > 0, `${where}: the bar is named`);
                const legend = await section.locator("[data-share-bar] li").allTextContents();
                assert.ok(legend.length >= 2 && legend.every((text) => /\d+%|<1%/.test(text)), `${where}: legend`);
                const parts = await section
                  .locator("[data-share-segment]")
                  .evaluateAll((els) => els.map((el) => getComputedStyle(el).backgroundColor));
                assert.ok(new Set(parts).size > 1, `${where}: parts differ in colour`);
                assert.ok(await section.getByText("Who asked").first().isVisible(), `${where}: who asked is shown`);
              }
              for (const text of scenario.words ?? [])
                await section.getByText(new RegExp(text)).first().waitFor({ state: "attached" });
            }
            await page.evaluate(() => document.fonts.ready);
            const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
            assert.ok(!overflow, `${where}: no horizontal overflow`);
            await page.evaluate(axe);
            const report = await page.evaluate(() =>
              window.axe.run(document, {
                runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
              }),
            );
            assert.deepEqual(
              report.violations.map((item) => `${item.id}: ${item.nodes.map((node) => node.target).join(", ")}`),
              [],
              `${where}: accessibility`,
            );
            if (shots)
              await page.screenshot({
                path: `${shots}/activity-doctor-${scenario.name}-${engineName}-${viewName}-${mode}.png`,
                fullPage: true,
              });
            assert.deepEqual(pageErrors, [], `${where}: page errors`);
            results.push(where);
            await page.close();
          }
        }
      }
    } finally {
      await browser.close();
    }
  }
  console.log(JSON.stringify({ cases: results.length }));
} finally {
  await server.close();
}
