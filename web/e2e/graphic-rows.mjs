// A graphic widget with compact rows in real Chromium and WebKit, on a desktop and a phone, in the default theme (light
// and dark) and Paper (light and dark): the figure, the big value, both lines, then the rows side by side on a desktop
// and wrapping on a phone, never past the card or the screen; words for every icon, one Ask button, no axe finding.
// A second card stacks its rows: every row's text is one line and all strips share the same left and right edges.
// Arguments: the `hz system theme list` JSON to answer with, and optionally a directory for one screenshot per case.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [themeFile, shots] = process.argv.slice(2);
assert.ok(themeFile, "usage: graphic-rows.mjs THEME_LIST_JSON [SCREENSHOT_DIR]");
const themeList = JSON.parse(readFileSync(themeFile, "utf8"));
assert.ok(
  themeList.themes.some((theme) => theme.name === "paper"),
  "the theme list carries Paper",
);
if (shots) mkdirSync(shots, { recursive: true });

const days = [
  ["Sun", "cloud-snow", "Snow", "-4 to 0°C", "0% rain"],
  ["Mon", "sun", "Sunny", "-2 to 3°C", "10% rain"],
  ["Tue", "cloud", "Cloudy", "1 to 4°C", "40% rain"],
  ["Wed", "cloud-rain", "Rain", "3 to 6°C", "80% rain"],
  ["Thu", "wind", "Windy", "2 to 5°C", "20% rain"],
];
const widgets = [
  {
    id: "weather:weather-today",
    module: "weather",
    plugin: "heinzel-weather",
    order: 100,
    refresh: 900,
    slots: { today: true },
    problem: null,
    widget: {
      kind: "graphic",
      label: "Weather today",
      value: "-3°C",
      caption: "Woodtown",
      detail: "Partly cloudy · feels like -7°C, wear a scarf",
      avatar: { accessories: ["scarf"] },
      icon: null,
      tone: "neutral",
      size: null,
      rows: days.map(([label, icon, icon_label, value, detail], n) => ({
        label,
        icon,
        icon_label,
        value,
        detail,
        hint: n === 0 ? "Snow until noon" : null,
        tone: n === 3 ? "warn" : "neutral",
        // A generic 24-hour strip on the first three rows, e.g. working hours in a zone and now.
        timeline:
          n < 3
            ? {
                summary: `Strip ${label}: works 09:00 to 17:00; now 14:20`,
                segments: [
                  { start_minute: 0, end_minute: 420, kind: "night" },
                  { start_minute: 540, end_minute: 1020, kind: "work" },
                  { start_minute: 1020, end_minute: 1320, kind: "off" },
                  { start_minute: 1320, end_minute: 1440, kind: "night" },
                ],
                now_minute: 860 + n * 60,
              }
            : null,
      })),
    },
  },
];
// Rows of clearly different text lengths, as a world clock has them.
const cities = [
  ["Rio", "09:20", null],
  ["London", "12:20", "+3h"],
  ["Johannesburg", "14:20", "you"],
  ["Kathmandu", "18:05", "+3h 45m"],
  ["Auckland", "Tue 01:20", "+11h"],
];
widgets.push({
  ...widgets[0],
  id: "clock:at-work",
  module: "clock",
  plugin: "heinzel-clock",
  order: 200,
  widget: {
    kind: "graphic",
    label: "Timezones",
    value: "14:20",
    caption: "Johannesburg · you · all at work 14:00-15:00",
    detail: null,
    avatar: null,
    icon: "globe",
    tone: "neutral",
    size: null,
    row_layout: "stacked",
    rows: cities.map(([label, value, detail], n) => ({
      label,
      value,
      detail,
      icon: n === 4 ? "moon" : "sun",
      icon_label: n === 4 ? "Night" : "Day",
      hint: null,
      tone: n === 2 ? "ok" : "neutral",
      timeline: {
        summary: `Works 09:00 to 17:00 in ${label}`,
        segments: [
          { start_minute: 0, end_minute: 180 + n * 60, kind: "night" },
          { start_minute: 360 + n * 60, end_minute: 840 + n * 60, kind: "work" },
          { start_minute: 840 + n * 60, end_minute: 1140 + n * 60, kind: "off" },
        ],
        now_minute: 860,
      },
    })),
  },
});
const THEMES = [
  ["default", "light"],
  ["default", "dark"],
  ["paper", "light"],
  ["paper", "dark"],
];
const VIEWPORTS = [
  ["desktop", { width: 1280, height: 800 }, false],
  ["phone", { width: 375, height: 760 }, true],
];

const server = await journeyServer("graphic-rows");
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
        for (const [theme, mode] of THEMES) {
          const where = `${engineName} ${viewName} ${theme} ${mode}`;
          const page = await browser.newPage({ viewport, isMobile: phone, hasTouch: phone });
          const unknown = [];
          const pageErrors = [];
          page.on("pageerror", (error) => pageErrors.push(String(error)));
          const answers = {
            "/api/system/ui/widgets": widgets,
            "/api/system/ui/list": [],
            "/api/system/theme/list": { ...themeList, selected: theme },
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
          const card = page.locator('[data-widget="weather:weather-today"]');
          await card.waitFor();
          if (theme === "paper")
            await page.waitForFunction(() => document.documentElement.hasAttribute("data-paper-theme"));
          await page.evaluate(() => document.fonts.ready);
          await page.evaluate(
            () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
          );
          const facts = await card.evaluate((element) => {
            const box = element.getBoundingClientRect();
            const rows = element.querySelector("[data-graphic-rows]");
            const items = rows ? [...rows.querySelectorAll(":scope > li")] : [];
            const boxes = items.map((item) => item.getBoundingClientRect());
            const value = [...element.querySelectorAll("p")].find((p) => p.textContent === "-3°C");
            const figure = element.querySelector("[role=img]:not([data-timeline])");
            const strips = [...element.querySelectorAll("[data-timeline]")].map((strip) => {
              const own = strip.getBoundingClientRect();
              const cell = strip.closest("li").getBoundingClientRect();
              const now = strip.querySelector("[data-now]").getBoundingClientRect();
              const height = (kind) => strip.querySelector(`[data-kind="${kind}"]`).getBoundingClientRect().height;
              return {
                name: strip.getAttribute("aria-label"),
                role: strip.getAttribute("role"),
                inside: own.left >= cell.left - 0.5 && own.right <= cell.right + 0.5 && own.width > 40,
                now: now.left >= own.left - 2 && now.right <= own.right + 2 && now.height >= own.height,
                // Kinds differ in shape, not only in colour.
                shapes: height("work") > height("off") && height("off") > height("night"),
              };
            });
            return {
              dark: document.documentElement.classList.contains("dark"),
              paper: document.documentElement.hasAttribute("data-paper-theme"),
              items: items.length,
              lines: new Set(boxes.map((b) => Math.round(b.top))).size,
              insideCard: boxes.every((b) => b.left >= box.left - 0.5 && b.right <= box.right + 0.5),
              insideScreen: box.left >= 0 && box.right <= document.documentElement.clientWidth,
              overflow: document.documentElement.scrollWidth > window.innerWidth,
              figureLeft:
                figure && value ? figure.getBoundingClientRect().right <= value.getBoundingClientRect().left : false,
              valueBig: value ? Number.parseFloat(getComputedStyle(value).fontSize) >= 28 : false,
              rowsBelow:
                rows && value ? rows.getBoundingClientRect().top >= value.getBoundingClientRect().bottom : false,
              hiddenIcons: [...(rows?.querySelectorAll("svg") ?? [])].every((svg) => svg.getAttribute("aria-hidden")),
              words: items.map((item) => item.querySelector(".sr-only")?.textContent ?? ""),
              hint: items[0]?.getAttribute("title") ?? null,
              strips,
              asks: [...element.querySelectorAll("button")].filter((b) =>
                /^Ask Helmi$/.test(b.textContent?.trim() ?? ""),
              ).length,
            };
          });
          assert.equal(facts.dark, mode === "dark", `${where}: mode`);
          assert.equal(facts.paper, theme === "paper", `${where}: Paper theme`);
          assert.equal(facts.items, 5, `${where}: five rows`);
          if (phone) assert.ok(facts.lines > 1, `${where}: the rows wrap on a phone`);
          else assert.equal(facts.lines, 1, `${where}: the rows sit side by side`);
          assert.ok(facts.insideCard, `${where}: every row inside the card`);
          assert.ok(facts.insideScreen, `${where}: the card inside the screen`);
          assert.ok(!facts.overflow, `${where}: no horizontal overflow`);
          assert.ok(facts.figureLeft, `${where}: the figure left of the value`);
          assert.ok(facts.valueBig, `${where}: the value large`);
          assert.ok(facts.rowsBelow, `${where}: the rows under the value`);
          assert.ok(facts.hiddenIcons, `${where}: row icons are decoration`);
          assert.deepEqual(
            facts.words,
            days.map((day) => day[2]),
            `${where}: words for every icon`,
          );
          assert.equal(facts.hint, "Snow until noon", `${where}: the hint is the tooltip`);
          assert.deepEqual(
            facts.strips.map((strip) => strip.name),
            ["Sun", "Mon", "Tue"].map((day) => `Strip ${day}: works 09:00 to 17:00; now 14:20`),
            `${where}: every strip named by its summary`,
          );
          for (const strip of facts.strips) {
            assert.equal(strip.role, "img", `${where}: a strip is one image`);
            assert.ok(strip.inside, `${where}: ${strip.name} inside its row`);
            assert.ok(strip.now, `${where}: ${strip.name} marks now`);
            assert.ok(strip.shapes, `${where}: ${strip.name} tells kinds apart by shape`);
          }
          assert.equal(facts.asks, 1, `${where}: one Ask button`);
          await card.getByRole("button", { name: "Ask Helmi" }).click();
          const asked = await page.evaluate(() => window.asked);
          assert.match(
            asked[0] ?? "",
            /Sun: Snow -4 to 0°C \(0% rain\) \[Strip Sun: works 09:00 to 17:00; now 14:20\]/,
            `${where}: Ask carries the rows and their strips`,
          );
          await page.evaluate(axe);
          const stacked = page.locator('[data-widget="clock:at-work"]');
          const stack = await stacked.evaluate((element) => {
            const list = element.querySelector('[data-graphic-rows="stacked"]').getBoundingClientRect();
            const card = element.getBoundingClientRect();
            return {
              inside: list.left >= card.left && list.right <= card.right,
              rows: [...element.querySelectorAll("[data-graphic-rows] > li")].map((item) => {
                const text = item.querySelector("[data-row-text]");
                const strip = item.querySelector("[data-timeline]").getBoundingClientRect();
                const parts = [...text.children].map((part) => part.getBoundingClientRect());
                return {
                  left: Math.round(strip.left - list.left),
                  right: Math.round(list.right - strip.right),
                  oneLine: parts.every((a) => parts.every((b) => a.top < b.bottom && b.top < a.bottom)),
                  fits: text.scrollWidth <= text.clientWidth,
                  below: strip.top >= text.getBoundingClientRect().bottom,
                };
              }),
            };
          });
          assert.ok(stack.inside, `${where}: the stacked rows inside their card`);
          assert.deepEqual(
            stack.rows,
            cities.map(() => ({ left: 0, right: 0, oneLine: true, fits: true, below: true })),
            `${where}: stacked strips at full width under one line of text`,
          );
          for (const target of [card, stacked]) {
            const report = await target.evaluate((element) =>
              window.axe.run(element, {
                runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
              }),
            );
            assert.deepEqual(
              report.violations.map((item) => `${item.id}: ${item.nodes.map((node) => node.target).join(", ")}`),
              [],
              `${where}: accessibility`,
            );
          }
          if (shots) {
            const name = `${engineName}-${viewName}-${theme}-${mode}`;
            await card.screenshot({ path: `${shots}/${name}.png` });
            await stacked.screenshot({ path: `${shots}/${name}-stacked.png` });
          }
          assert.deepEqual(pageErrors, [], `${where}: page errors`);
          assert.deepEqual(unknown, [], `${where}: requests outside the fixture`);
          results.push({ browser: engineName, viewport: viewName, theme, mode });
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
