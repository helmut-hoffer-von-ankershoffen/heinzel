// The meeting surfaces in real browsers (Chromium and WebKit; phone and desktop; light and dark): the app's calendar
// sidebar, the footer pane's compact cards, the Today tile and the menu bar window page, one run per shared fixture
// answer (tests/fixtures/meetings). Each is checked with axe (WCAG 2.2 AA, colour contrast included) and has no
// horizontal overflow. All API calls are answered locally. Optional argument: a directory for the screenshots.
import assert from "node:assert/strict";
import { mkdirSync, readdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
// The second argument, a part of `chromium phone light next sidebar`, runs only the pages whose name has it.
const [shots, only = ""] = process.argv.slice(2);
if (shots) mkdirSync(shots, { recursive: true });

const dir = new URL("../../tests/fixtures/meetings/", import.meta.url);
const fixtures = Object.fromEntries(
  readdirSync(dir)
    .filter((file) => file.endsWith(".json"))
    .map((file) => [file.replace(/\.json$/, ""), JSON.parse(readFileSync(new URL(file, dir), "utf8")).expected]),
);
// Every answer side by side in the day and the week, each in a 15 minute block too: axe checks their contrast.
const ANSWERS = [
  ["Agreed with a longer title that wraps", "accepted"],
  ["My own block", null],
  ["Perhaps", "tentative"],
  ["Open question", "pending"],
  ["No thanks", "declined"],
];
const answered = (now) =>
  ANSWERS.map(([title, response], index) => {
    const start = Date.parse(now) + (index + 4) * 15 * 60_000;
    return {
      id: `answer-${index}`,
      title,
      start: new Date(start).toISOString(),
      end: new Date(start + 15 * 60_000).toISOString(),
      all_day: false,
      response,
      location: "Room Linde",
    };
  });
const week = {
  timezone: "UTC",
  since: "2026-12-06T23:00:00Z",
  until: "2026-12-13T23:00:00Z",
  events: [],
  problem: null,
  fix: null,
  calendars: [
    { id: "a", title: "Work", primary: true },
    { id: "b", title: "Family", primary: false },
  ],
  adapter: "fake",
  excluded: [],
};
/** The week in one line, with the sign that says where its counts come from. */
const weekLine = {
  meetings: 17,
  in_time: 14,
  unknown: 2,
  given: 35,
  joined: 6,
  on_time: 5,
  about: { where: "Your calendar's planned times.", missing: "How a meeting ended when you pressed nothing." },
};
const widgets = [
  {
    id: "clock:zones",
    module: "clock",
    plugin: "heinzel-clock",
    order: 300,
    refresh: 300,
    problem: null,
    menu_bar: "medium",
    title: "World clock",
    slots: { today: false },
    widget: {
      kind: "list",
      title: "World clock",
      items: [
        { text: "Berlin", tone: "ok", detail: "09:30" },
        { text: "Tokyo", tone: "neutral", detail: "17:30" },
      ],
    },
  },
];
const VIEWPORTS = [
  ["phone", { width: 390, height: 844 }, true],
  ["desktop", { width: 1440, height: 900 }, false],
];
const SURFACES = [
  ["sidebar", ""],
  ["footer", ""],
  ["tile", ""],
  ["window", "&width=650"],
  ["window", "&width=410"],
];

const server = await journeyServer("meeting-cards");
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const results = [];
const failures = [];
async function checkLayout(page, where, surface) {
  await page.evaluate(axe);
  const report = await page.evaluate(() =>
    window.axe.run(document.body, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    }),
  );
  const ids = report.violations.map((item) => `${item.id}: ${item.nodes[0]?.html.slice(0, 120)}`);
  if (ids.length) failures.push(`${where}: ${ids.join(" | ")}`);
  const fits = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  if (!fits && surface !== "window") failures.push(`${where}: horizontal overflow`);
}

try {
  for (const [engineName, engine] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const browser = await engine.launch();
    try {
      for (const [viewName, viewport, mobile] of VIEWPORTS) {
        for (const mode of ["light", "dark"]) {
          const context = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, colorScheme: mode });
          for (const [name, cards] of Object.entries(fixtures)) {
            const page = await context.newPage();
            await page.addInitScript(() => localStorage.setItem("hz.calendar.declined", "shown"));
            const pageErrors = [];
            page.on("pageerror", (error) => pageErrors.push(String(error)));
            await page.clock.setFixedTime(new Date(cards.now));
            await page.route(
              (url) => url.pathname.startsWith("/api/"),
              (route) => {
                const path = new URL(route.request().url()).pathname;
                const answer = {
                  "/api/org/meetings": { ...cards, week: cards.week ?? weekLine },
                  "/api/org/calendar": { ...week, events: answered(cards.now), answerable: true },
                  "/api/org/calendar-reminders-status": { enabled: true, service: "running", owner: "daemon" },
                  "/api/system/ui/widgets": widgets,
                }[path];
                return route.fulfill(
                  answer === undefined ? { status: 404, json: { error: "fixture" } } : { json: answer },
                );
              },
            );
            for (const [surface, extra] of SURFACES) {
              const where = `${engineName} ${viewName} ${mode} ${name} ${surface}${extra}`;
              if (!only.split(" ").every((part) => where.includes(part))) continue;
              // The menu bar window is its own native window: its page's viewport is the window's width.
              const windowWidth = Number(/width=(\d+)/.exec(extra)?.[1]);
              await page.setViewportSize({ width: windowWidth || viewport.width, height: viewport.height });
              await page.goto(
                `http://127.0.0.1:${address.port}/e2e/meeting-cards.html?surface=${surface}&mode=${mode}${extra}`,
              );
              await page.waitForLoadState("networkidle");
              await page.waitForTimeout(250);
              if (surface === "tile" && name === "next") {
                const tile = page.locator('[data-widget="meeting-tile"]');
                const control = tile.getByRole("button", { name: "Use two columns for Calendar" });
                if (mobile) {
                  assert.equal(await control.isVisible(), false, where);
                  assert.equal(await tile.evaluate((node) => getComputedStyle(node).gridColumnStart), "auto", where);
                } else {
                  await control.click();
                  assert.equal(await tile.evaluate((node) => getComputedStyle(node).gridColumnStart), "span 2", where);
                  // The size preference survives refresh and fits one column under the desktop breakpoint.
                  await page.reload();
                  await control.waitFor();
                  assert.equal(await control.getAttribute("aria-pressed"), "true", where);
                  await page.waitForLoadState("networkidle");
                  await checkLayout(page, `${where} wide`, surface);
                  const expanded = await tile.boundingBox();
                  const neighbour = await page.locator("[data-neighbour]").boundingBox();
                  assert(expanded && neighbour, where);
                  assert(expanded.width > 2 * neighbour.width - 1, where);
                  assert(
                    neighbour.x >= expanded.x + expanded.width || neighbour.y >= expanded.y + expanded.height,
                    where,
                  );
                  if (shots)
                    await page.screenshot({ path: `${shots}/${engineName}-${mode}-wide-calendar.png`, fullPage: true });
                  await page.setViewportSize({ width: 470, height: viewport.height });
                  assert.equal(await control.isVisible(), false, where);
                  assert.equal(await tile.evaluate((node) => getComputedStyle(node).gridColumnStart), "auto", where);
                  await page.setViewportSize(viewport);
                  await control.click();
                  assert.equal(await tile.evaluate((node) => getComputedStyle(node).gridColumnStart), "auto", where);
                }
              }
              await checkLayout(page, where, surface);
              if (pageErrors.length) failures.push(`${where}: page errors ${pageErrors.join(";")}`);
              if (shots) {
                const tag = `${engineName}-${viewName}-${mode}-${name}-${surface}${extra.replace(/\D/g, "")}`;
                await page.screenshot({ path: `${shots}/${tag}.png`, fullPage: surface !== "sidebar" });
              }
              results.push(where);
            }
            await page.close();
          }
          await context.close();
        }
      }
    } finally {
      await browser.close();
    }
  }
  console.log(JSON.stringify({ pages: results.length, failures }, null, 1));
  assert.deepEqual(failures, []);
} finally {
  await server.close();
}
