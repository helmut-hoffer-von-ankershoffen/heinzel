// The About dialog's Plugins table in Chromium and WebKit, on desktop and a phone: every "first-party" tag sits at the
// Source column's right edge, so the tags line up, and the source text stays on the left. Local API mocks only.
// Optional argument: a directory for one screenshot per browser and width.
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const [shots] = process.argv.slice(2);
if (shots) mkdirSync(shots, { recursive: true });
const FIRST = "https://github.com/helmut-hoffer-von-ankershoffen/";
const plugin = (name, source, firstParty) => ({
  name,
  version: "1.0.0",
  source,
  repository: firstParty ? `${FIRST}${name}` : null,
  installed: "2026-11-01T09:05:00Z",
});
const answers = {
  "/api/system/info": {
    version: "1.2.3",
    installed: "2026-11-08T05:31:00Z",
    repository: `${FIRST}heinzel`,
    python_version: "3.14.1",
    python_executable: "/py",
    platform: "macOS",
    installation: "uv tool",
    latest_release: null,
    plugins: [
      plugin("heinzel-calendar", "PyPI", true),
      plugin("heinzel-weather", "git", true),
      plugin("heinzel-community-notes", "PyPI", false),
      plugin("heinzel-tracker", "local path", true),
    ],
  },
  "/api/workspace-version": { web: { version: "1.2.3" }, installed: { version: "1.2.3" } },
};
const VIEWPORTS = [
  { name: "desktop", viewport: { width: 1280, height: 800 } },
  { name: "phone", viewport: { width: 375, height: 760 }, isMobile: true, hasTouch: true },
];

const server = await journeyServer("about-plugins");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const results = [];
try {
  for (const [name, engine] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const browser = await engine.launch();
    try {
      for (const { name: width, ...options } of VIEWPORTS) {
        const page = await browser.newPage(options);
        await page.route(
          (url) => url.pathname.startsWith("/api/"),
          (route) => {
            const path = new URL(route.request().url()).pathname;
            return path in answers
              ? route.fulfill({ json: answers[path] })
              : route.fulfill({ status: 404, json: { error: "not in this fixture" } });
          },
        );
        await page.goto(`http://127.0.0.1:${address.port}/e2e/about-plugins.html`);
        await page.waitForFunction(() => typeof window.openAbout === "function");
        await page.evaluate(() => window.openAbout());
        const table = page.getByRole("dialog").getByRole("table");
        await table
          .getByRole("row")
          .nth(4)
          .waitFor()
          .catch(async (error) => {
            // Hosted-only so far: keep what the page showed, so the artifact says why a row is missing.
            if (shots) {
              await page.screenshot({ path: `${shots}/about-plugins-failure-${name}-${width}.png`, fullPage: true });
              writeFileSync(`${shots}/about-plugins-failure-${name}-${width}.html`, await page.content());
            }
            throw error;
          });
        const facts = await table.evaluate((element) =>
          [...element.querySelectorAll("tbody tr")].map((row) => {
            const cell = row.children[2].getBoundingClientRect();
            const source = row.children[2].querySelector("span:first-child").getBoundingClientRect();
            const tag = row.querySelector("[data-first-party]")?.getBoundingClientRect();
            const padding = Number.parseFloat(getComputedStyle(row.children[2]).paddingRight);
            return {
              cellLeft: cell.left,
              contentRight: cell.right - padding,
              sourceLeft: source.left,
              sourceRight: source.right,
              sourceLines: Math.round(source.height / Number.parseFloat(getComputedStyle(row.children[2]).lineHeight)),
              tagLeft: tag?.left ?? null,
              tagRight: tag?.right ?? null,
            };
          }),
        );
        const where = `${name} ${width}`;
        const tagged = facts.filter((row) => row.tagRight !== null);
        assert.equal(tagged.length, 3, `${where}: three first-party tags`);
        for (const row of tagged) {
          assert.ok(Math.abs(row.tagRight - row.contentRight) <= 1, `${where}: tag at the column's right edge`);
          assert.ok(row.sourceRight <= row.tagLeft, `${where}: the source before its tag`);
        }
        const rights = tagged.map((row) => Math.round(row.tagRight));
        assert.ok(Math.max(...rights) - Math.min(...rights) <= 1, `${where}: the tags line up, got ${rights}`);
        for (const row of facts)
          assert.ok(Math.abs(row.sourceLeft - row.cellLeft) <= 1, `${where}: source on the left`);
        assert.equal(
          await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
          true,
          `${where}: no sideways scroll`,
        );
        if (shots) await page.screenshot({ path: `${shots}/about-plugins-${name}-${width}.png` });
        results.push({ browser: name, viewport: width, tags: tagged.length });
        await page.close();
      }
    } finally {
      await browser.close();
    }
  }
} finally {
  await server.close();
}
console.log(JSON.stringify(results));
