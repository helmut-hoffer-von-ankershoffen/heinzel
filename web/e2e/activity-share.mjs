// The process activity card (ADR 0184): a graphic with a stacked share bar and its legend, and a second view with the
// process facts, in real Chromium and WebKit, on a desktop and a phone, light and dark. The bar is one named image,
// every part has its words and percent in the legend, parts take different series colours, nothing leaves the card or
// the screen, long names are shown whole (wrapped, not clipped), the view strip shows no scrollbar, and axe finds
// nothing. Reuses the graphic-rows page (the real Today widgets with production styles).
// Arguments: a JSON file of `[{name, views}]` made by the Python side from the real widget, and optionally a directory
// for one screenshot per case.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [fixtureFile, shots] = process.argv.slice(2);
assert.ok(fixtureFile, "usage: activity-share.mjs VIEWS_JSON [SCREENSHOT_DIR]");
const scenarios = JSON.parse(readFileSync(fixtureFile, "utf8"));
if (shots) mkdirSync(shots, { recursive: true });

const entryOf = ({ name, views }, order) => ({
  id: `system:process-activity-${name}`,
  module: "system",
  plugin: null,
  order,
  refresh: 60,
  slots: { today: true },
  problem: null,
  widget: views[0].widget,
  views,
  selected: null,
});
const widgets = scenarios.map(entryOf);
const MODES = ["light", "dark"];
const VIEWPORTS = [
  ["desktop", { width: 1280, height: 800 }, false],
  ["phone", { width: 375, height: 760 }, true],
];
const THEME_LIST = { themes: [{ name: "default", label: "Heinzel", description: "The default" }], selected: "default" };

const server = await journeyServer("activity-share");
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
          const where = `${engineName} ${viewName} ${mode}`;
          const page = await browser.newPage({ viewport, isMobile: phone, hasTouch: phone });
          const unknown = [];
          const pageErrors = [];
          page.on("pageerror", (error) => pageErrors.push(String(error)));
          const answers = {
            "/api/system/ui/widgets": widgets,
            "/api/system/ui/list": [],
            "/api/system/ui/select": [],
            "/api/system/theme/list": THEME_LIST,
            "/api/system/theme/signals": { daypart: "day", weather: null, refresh: 3600 },
          };
          await page.route(
            (url) => url.pathname.startsWith("/api/"),
            (route) => {
              const path = new URL(route.request().url()).pathname;
              if (path in answers) return route.fulfill({ json: answers[path] });
              unknown.push(path);
              return route.fulfill({ status: 404, json: { error: "not in this fixture" } });
            },
          );
          await page.goto(`http://127.0.0.1:${address.port}/e2e/graphic-rows.html?mode=${mode}`);
          for (const [n, scenario] of scenarios.entries()) {
            const card = page.locator(`[data-widget="${widgets[n].id}"]`);
            await card.waitFor();
            await page.evaluate(() => document.fonts.ready);
            await page.evaluate(
              () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
            );
            const bars = scenario.views[0].widget.shares;
            const facts = await card.evaluate((element) => {
              const box = element.getBoundingClientRect();
              const bar = element.querySelector("[data-share-bar] [role=img]");
              const barBox = bar.getBoundingClientRect();
              const parts = [...bar.querySelectorAll("[data-share-segment]")];
              const legend = [...element.querySelectorAll("[data-share-bar] li")];
              const colours = parts.map((part) => getComputedStyle(part).backgroundColor);
              return {
                name: bar.getAttribute("aria-label"),
                parts: parts.length,
                legend: legend.map((li) => li.textContent),
                swatches: legend.map((li) => getComputedStyle(li.querySelector("i")).backgroundColor),
                colours,
                distinct: new Set(colours).size === colours.length,
                insideCard: barBox.left >= box.left - 0.5 && barBox.right <= box.right + 0.5,
                wide: barBox.width > box.width * 0.6,
                insideScreen: box.left >= 0 && box.right <= document.documentElement.clientWidth,
                overflow: document.documentElement.scrollWidth > window.innerWidth,
                // Every legend name is whole and not clipped: wrapped onto at most two lines, never cut to one.
                names: legend.map((li) => {
                  const name = li.querySelector("[title]");
                  return {
                    text: name.textContent,
                    title: name.getAttribute("title"),
                    clipped: name.scrollWidth > name.clientWidth + 1 || name.scrollHeight > name.clientHeight + 1,
                  };
                }),
                legendOverflow: (() => {
                  const list = element.querySelector("[data-share-bar] ul");
                  return list.scrollWidth > list.clientWidth + 1;
                })(),
                // The view strip scrolls sideways between views but never shows a bar over the legend's last row.
                stripBar: (() => {
                  const strip = element.querySelector("[data-view-strip]");
                  return {
                    width: getComputedStyle(strip).scrollbarWidth,
                    gutter: strip.offsetHeight - strip.clientHeight,
                  };
                })(),
                legendInside: legend.every((li) => {
                  const b = li.getBoundingClientRect();
                  return b.left >= box.left - 0.5 && b.right <= box.right + 0.5 && li.scrollWidth <= li.clientWidth + 1;
                }),
                big: element.textContent,
                // Each legend row: what its name shows, the whole name it keeps for screen readers and the
                // tooltip, and whether any two of its parts (swatch, name, kind, percent) overlap.
                rows: legend.map((li) => {
                  const name = li.querySelector("[data-fitted-name]");
                  const parts = [li.querySelector("i"), name, ...li.querySelectorAll(":scope > span:last-child")];
                  const kind = name.nextElementSibling;
                  if (kind) parts.push(kind);
                  const boxes = parts.map((part) => part.getBoundingClientRect());
                  const overlap = boxes.some((a, i) =>
                    boxes.some(
                      (b, j) =>
                        j > i &&
                        a.left < b.right - 0.5 &&
                        b.left < a.right - 0.5 &&
                        a.top < b.bottom - 0.5 &&
                        b.top < a.bottom - 0.5,
                    ),
                  );
                  return {
                    shown: name.querySelector("span").textContent,
                    whole: name.getAttribute("title"),
                    spoken: name.textContent.includes(name.getAttribute("title")),
                    overlap,
                  };
                }),
              };
            });
            assert.equal(facts.name, bars.summary, `${where} ${scenario.name}: the bar is named by its summary`);
            assert.equal(facts.parts, bars.segments.length, `${where} ${scenario.name}: one part per segment`);
            assert.ok(facts.distinct, `${where} ${scenario.name}: parts differ in colour`);
            assert.deepEqual(facts.swatches, facts.colours, `${where} ${scenario.name}: swatches match the parts`);
            for (const [i, segment] of bars.segments.entries()) {
              const row = facts.rows[i];
              assert.equal(row.whole, segment.label, `${where}: the tooltip has the whole name ${segment.label}`);
              assert.ok(row.spoken, `${where}: screen readers hear the whole name ${segment.label}`);
              assert.ok(!row.overlap, `${where}: nothing in the row of ${segment.label} overlaps`);
              if (row.shown !== segment.label) {
                // Shortened only in the middle of a dotted name, keeping its last segment.
                assert.ok(row.shown.includes("…"), `${where}: ${row.shown} is marked as shortened`);
                assert.ok(segment.label.endsWith(row.shown.split("…")[1]), `${where}: ${row.shown} keeps the end`);
              }
              if (viewName === "desktop" && segment.label.length <= 40)
                assert.equal(row.shown, segment.label, `${where}: ${segment.label} has room and is shown whole`);
              assert.match(facts.legend[i], /\d+%|<1%/, `${where}: legend has a percent`);
            }
            assert.ok(facts.insideCard && facts.wide, `${where} ${scenario.name}: the bar spans the card`);
            assert.ok(facts.insideScreen && !facts.overflow, `${where} ${scenario.name}: no horizontal overflow`);
            assert.ok(facts.legendInside, `${where} ${scenario.name}: the legend fits the card`);
            assert.ok(!facts.legendOverflow, `${where} ${scenario.name}: the legend has no horizontal overflow`);
            assert.deepEqual(
              facts.stripBar,
              { width: "none", gutter: 0 },
              `${where} ${scenario.name}: the view strip shows no scrollbar`,
            );
            for (const [i, segment] of bars.segments.entries()) {
              const name = facts.names[i];
              assert.equal(name.text, segment.label, `${where}: the legend shows ${segment.label} whole`);
              assert.equal(name.title, segment.label, `${where}: ${segment.label} is whole in its tooltip`);
              assert.ok(!name.clipped, `${where}: ${segment.label} is not clipped`);
            }
            assert.ok(
              facts.big.includes(scenario.views[0].widget.value),
              `${where} ${scenario.name}: the big figure is shown`,
            );
            await page.evaluate(axe);
            const report = await card.evaluate((element) =>
              window.axe.run(element, {
                runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
              }),
            );
            assert.deepEqual(
              report.violations.map((item) => `${item.id}: ${item.nodes.map((node) => node.target).join(", ")}`),
              [],
              `${where} ${scenario.name}: accessibility`,
            );
            if (shots)
              await card.screenshot({
                path: `${shots}/activity-${scenario.name}-${engineName}-${viewName}-${mode}.png`,
              });
          }
          // The second view: the process facts, reached by the dots under the card.
          const first = page.locator(`[data-widget="${widgets[0].id}"]`);
          await first.getByRole("tab", { name: "Process" }).click();
          await first
            .getByText(/pid \d+/)
            .first()
            .waitFor();
          // The strip scrolls smoothly to the second view; wait until it has settled.
          await first.locator('[data-view="process"]').evaluate(async (panel) => {
            const strip = panel.parentElement;
            let last = -1;
            while (strip.scrollLeft !== last) {
              last = strip.scrollLeft;
              await new Promise((resolve) => setTimeout(resolve, 150));
            }
          });
          assert.equal(
            await first.getByRole("tab", { name: "Process" }).getAttribute("aria-selected"),
            "true",
            `${where}: the process view is the one showing`,
          );
          assert.equal(
            await first.locator('[data-view="process"] [data-share-bar]').count(),
            0,
            `${where}: the process view has no bar`,
          );
          if (shots)
            await first.screenshot({ path: `${shots}/activity-process-${engineName}-${viewName}-${mode}.png` });
          assert.deepEqual(pageErrors, [], `${where}: page errors`);
          assert.deepEqual(unknown, [], `${where}: requests outside the fixture`);
          results.push({ browser: engineName, viewport: viewName, mode });
          await page.close();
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
