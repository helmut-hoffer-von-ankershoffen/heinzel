// Every Today card with a page opens it from the same corner (ADR 0056, `detail`): in real Chromium and WebKit, on a
// desktop and a phone, light and dark, each card's Open button is in the card's top-right chrome left of Hide, named
// "Open <title>", reachable by keyboard, and lands on the page the widget declared; a view with a page of its own
// wins; a card without a page has no Open button; axe finds nothing. Reuses the real Today widgets with production
// styles (widget-detail.html).
// Arguments: a JSON file of `{entries, cases}` made by the Python side, and optionally a directory for screenshots.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [fixtureFile, shots] = process.argv.slice(2);
assert.ok(fixtureFile, "usage: widget-detail.mjs FIXTURE_JSON [SCREENSHOT_DIR]");
const { entries, cases, closed } = JSON.parse(readFileSync(fixtureFile, "utf8"));
if (shots) mkdirSync(shots, { recursive: true });
const MODES = ["light", "dark"];
const VIEWPORTS = [
  ["desktop", { width: 1280, height: 900 }, false],
  ["phone", { width: 375, height: 812 }, true],
];
const THEME_LIST = { themes: [{ name: "default", label: "Heinzel", description: "The default" }], selected: "default" };

const server = await journeyServer("widget-detail");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const results = [];

async function open(browser, viewport, phone, mode) {
  const page = await browser.newPage({ viewport, isMobile: phone, hasTouch: phone });
  const unknown = [];
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const answers = {
    "/api/system/ui/widgets": entries,
    "/api/system/ui/list": [],
    "/api/system/ui/select": [],
    "/api/system/theme/list": THEME_LIST,
    "/api/system/theme/signals": { daypart: "day", weather: null, refresh: 3600 },
  };
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    (route) => {
      const url = new URL(route.request().url());
      const item = url.searchParams.get("item");
      if (url.pathname === "/api/system/ui/widgets" && item)
        return route.fulfill({ json: entries.filter((entry) => entry.id === item) });
      if (url.pathname in answers) return route.fulfill({ json: answers[url.pathname] });
      unknown.push(url.pathname);
      return route.fulfill({ status: 404, json: { error: "not in this fixture" } });
    },
  );
  await page.goto(`http://127.0.0.1:${address.port}/e2e/widget-detail.html?mode=${mode}`);
  await page.locator(`[data-widget="${entries[0].id}"]`).waitFor();
  await page.evaluate(() => document.fonts.ready);
  return { page, unknown, errors };
}

try {
  for (const [engineName, engine] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const browser = await engine.launch();
    try {
      for (const [viewName, viewport, phone] of VIEWPORTS) {
        for (const mode of MODES) {
          const where = `${engineName} ${viewName} ${mode}`;
          const { page, unknown, errors } = await open(browser, viewport, phone, mode);
          // A 320px phone can leave just 232px for a card after navigation and page padding.
          // Constrain the actual rendered card, not the viewport, and restore it for the navigation checks.
          const narrow = await page.locator('[data-widget="work:today"]').evaluate((card) => {
            card.style.maxWidth = "232px";
            const headline = card.querySelector("p");
            const buttons = card.querySelector("[data-pane-chrome]").getBoundingClientRect();
            const metrics = [...card.querySelectorAll("[data-graphic-rows] li")];
            const result = {
              clipped: [...card.querySelectorAll("span, p")].some(
                (node) =>
                  !node.classList.contains("sr-only") &&
                  node.clientWidth > 0 &&
                  node.scrollWidth > node.clientWidth + 1,
              ),
              clear: headline.getBoundingClientRect().top >= buttons.bottom - 0.5,
              sameBaseline:
                metrics.length === 2 &&
                Math.abs(
                  metrics[0].querySelector("svg").getBoundingClientRect().top -
                    metrics[1].querySelector("svg").getBoundingClientRect().top,
                ) < 1,
            };
            card.style.removeProperty("max-width");
            return result;
          });
          assert.deepEqual(narrow, { clipped: false, clear: true, sameBaseline: true }, where);
          // Every card with a page has its Open button in the corner chrome, left of Hide; one without has none.
          for (const { id, title } of cases) {
            const card = page.locator(`[data-widget="${id}"]`);
            const button = card.getByRole("button", { name: `Open ${title}`, exact: true });
            assert.equal(await button.count(), 1, `${where}: ${id} has one Open button`);
            const geometry = await card.evaluate((element, name) => {
              const box = element.getBoundingClientRect();
              const opener = [...element.querySelectorAll("button")].find((b) => b.getAttribute("aria-label") === name);
              const hide = element.querySelector("[data-pane-chrome] button:last-child");
              const o = opener.getBoundingClientRect();
              const h = hide.getBoundingClientRect();
              const head = element.querySelector("[data-widget-head]")?.getBoundingClientRect();
              return {
                inChrome: Boolean(opener.closest("[data-pane-chrome]")),
                corner: box.right - o.right < 60 + h.width && o.top - box.top < 16,
                leftOfHide: o.right <= h.left + 0.5 && Math.abs(o.top - h.top) < 1,
                clearOfHead:
                  !head ||
                  head.right -
                    Number.parseFloat(getComputedStyle(element.querySelector("[data-widget-head]")).paddingRight) <=
                    o.left + 0.5,
                size: [o.width, o.height],
              };
            }, `Open ${title}`);
            assert.ok(geometry.inChrome && geometry.corner, `${where}: ${id} Open sits in the top-right corner`);
            assert.ok(geometry.leftOfHide, `${where}: ${id} Open sits left of Hide`);
            assert.ok(geometry.clearOfHead, `${where}: ${id} head text keeps clear of the corner buttons`);
            assert.ok(geometry.size[0] >= 24 && geometry.size[1] >= 24, `${where}: ${id} Open is at least 24 px`);
          }
          for (const id of closed)
            assert.equal(
              await page.locator(`[data-widget="${id}"] [data-widget-open]`).count(),
              0,
              `${where}: ${id} has no page and no Open button`,
            );
          await page.evaluate(axe);
          const report = await page.evaluate(() =>
            window.axe.run(document.querySelector('[aria-label="Today"]'), {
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
              path: `${shots}/widget-detail-${engineName}-${viewName}-${mode}.png`,
              fullPage: true,
            });
          await page.close();
          // Each Open lands on its page: by click, and the first by keyboard (focus, then Enter).
          for (const [n, { id, title, view, lands }] of cases.entries()) {
            const fresh = await open(browser, viewport, phone, mode);
            const card = fresh.page.locator(`[data-widget="${id}"]`);
            if (view) {
              await card.getByRole("tab", { name: view, exact: true }).click();
              await card.locator(`[role=tabpanel][aria-label="${view}"]`).waitFor();
              await fresh.page.waitForTimeout(400);
            }
            const button = card.getByRole("button", { name: `Open ${title}`, exact: true });
            if (n === 0) {
              await button.focus();
              await fresh.page.keyboard.press("Enter");
            } else await button.click();
            const landed = await fresh.page
              .locator(`[data-landed="${lands}"]`)
              .waitFor({ timeout: 5000 })
              .then(
                () => lands,
                () => fresh.page.locator("[data-landed]").first().getAttribute("data-landed"),
              );
            assert.equal(landed, lands, `${where}: Open ${title} lands on ${lands}`);
            assert.deepEqual(fresh.errors, [], `${where}: page errors`);
            assert.deepEqual(fresh.unknown, [], `${where}: requests outside the fixture`);
            await fresh.page.close();
          }
          assert.deepEqual(errors, [], `${where}: page errors`);
          assert.deepEqual(unknown, [], `${where}: requests outside the fixture`);
          results.push({ browser: engineName, viewport: viewName, mode });
        }
      }
    } finally {
      await browser.close();
    }
  }
  console.log(JSON.stringify(results));
} finally {
  await server.close();
}
