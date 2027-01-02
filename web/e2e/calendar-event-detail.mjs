// A calendar event's details in real browsers (Chromium and WebKit; phone and desktop; light and dark): a click on
// a row of the app's calendar sidebar opens the details sheet, Enter opens it from the keyboard, Escape closes it and
// the focus is back on the row; the Mac menu bar window's page shows the same details in its column. Each open sheet
// is checked with axe (WCAG 2.2 AA). All API calls are answered locally. Optional argument: a screenshot directory.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [shots] = process.argv.slice(2);
if (shots) mkdirSync(shots, { recursive: true });

const NOW = "2026-12-08T09:00:00Z";
const planning = {
  id: "plan",
  calendar_id: "a",
  title: "Quarterly planning",
  start: "2026-12-08T13:00:00Z",
  end: "2026-12-08T14:30:00Z",
  all_day: false,
  location: "Berlin office, 3rd floor",
  rooms: ["Room Lovelace", "Projector"],
  conference_url: "https://meet.google.com/abc-defg-hij",
  url: "https://calendar.google.com/calendar/event?eid=1",
  organizer: { name: "Ada Lovelace", email: "ada@example.com" },
  response: "accepted",
  attendees: [
    { name: "Ada Lovelace", email: "ada@example.com", response: "accepted" },
    { name: "Bob Builder", email: "bob@example.com", response: "accepted", optional: true },
    { name: "Cy Twombly", email: "cy@example.com", response: "tentative" },
    { email: "dee@example.com", response: "pending" },
    { name: "Eve Example", email: "eve@example.com", response: "declined" },
  ],
  description: "Agenda:\n1. Numbers\nSlides: https://docs.example.com/q4 <b>bold?</b>",
};
const secret = {
  id: "1on1",
  calendar_id: "a",
  title: "One to one",
  start: "2026-12-08T15:00:00Z",
  end: "2026-12-08T15:30:00Z",
  all_day: false,
  private: true,
  withheld: ["attendees", "rooms"],
};
const week = {
  timezone: "Europe/Berlin",
  since: "2026-12-06T23:00:00Z",
  until: "2026-12-13T23:00:00Z",
  events: [planning, secret],
  problem: null,
  fix: null,
  calendars: [{ id: "a", title: "Work", primary: true }],
  adapter: "fake",
  excluded: [],
  web: { label: "Google Calendar", week: "https://calendar.google.com/calendar/r/week", days: {} },
};
// biome-ignore lint/suspicious/noThenProperty: `then` is the answer's own field
const meetings = { v: 1, now: NOW, timezone: "Europe/Berlin", first: null, then: null, web_label: "Google Calendar" }; // NOSONAR: `then` is the answer's own field
const VIEWPORTS = [
  ["phone", { width: 390, height: 844 }, true],
  ["desktop", { width: 1440, height: 900 }, false],
];

const server = await journeyServer("meeting-cards");
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const results = [];
const failures = [];

/** Axe on the open details; the ids of what fails. */
async function audit(page, sheet) {
  await page.evaluate(axe);
  const report = await sheet.evaluate((node) =>
    window.axe.run(node, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    }),
  );
  return report.violations.map((item) => `${item.id}: ${item.nodes[0]?.html.slice(0, 120)}`);
}

/** Deliver the meetings read after a real press on an already visible agenda row. */
async function pressDuringMeetingsRead(page, where, inline) {
  const deliver = Promise.withResolvers();
  await page.route("**/api/org/meetings", async (route) => {
    await deliver.promise;
    await route.fulfill({ json: meetings });
  });
  await page.addInitScript(() => {
    window.heinzelDesktop = {
      menuBar: {
        post(message) {
          if (message.type === "meetings") window.receivedMeetings = true;
        },
      },
    };
  });
  await page.reload();
  const row = page.getByRole("button", { name: /Quarterly planning/ });
  await row.scrollIntoViewIfNeeded();
  const before = await row.boundingBox();
  assert.ok(before, where);
  await page.mouse.move(before.x + before.width / 2, before.y + before.height / 2);
  await page.mouse.down();
  deliver.resolve();
  // This message comes from the rendered page, after React has handled the successful read.
  await page.waitForFunction(() => window.receivedMeetings);
  const held = await row.boundingBox();
  assert.ok(held && Math.abs(held.y - before.y) < 1, `${where}: the row moved during the press`);
  await page.mouse.up();
  await inline.waitFor();
  assert.match(await inline.textContent(), /Guests \(5\)/);
  await page.keyboard.press("Escape");
  await inline.waitFor({ state: "detached" });
  await page.getByText("Nothing until the end of tomorrow.", { exact: true }).waitFor();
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
          const where = `${engineName} ${viewName} ${mode}`;
          const context = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, colorScheme: mode });
          const page = await context.newPage();
          const pageErrors = [];
          page.on("pageerror", (error) => pageErrors.push(String(error)));
          await page.clock.setFixedTime(new Date(NOW));
          await page.addInitScript(() => localStorage.setItem("hz.calendar.view", "today"));
          await page.route(
            (url) => url.pathname.startsWith("/api/"),
            (route) => {
              const path = new URL(route.request().url()).pathname;
              const answer = {
                "/api/org/meetings": meetings,
                "/api/org/calendar": week,
                "/api/org/calendar-reminders-status": { enabled: true, service: "running", owner: "daemon" },
                "/api/system/ui/widgets": [],
              }[path];
              return route.fulfill(
                answer === undefined ? { status: 404, json: { error: "fixture" } } : { json: answer },
              );
            },
          );

          // The sidebar: a click opens the sheet over the panel.
          await page.goto(`http://127.0.0.1:${address.port}/e2e/meeting-cards.html?surface=sidebar&mode=${mode}`);
          const panel = page.getByRole("region", { name: "Calendar", exact: true });
          const row = panel.getByRole("button", { name: /Quarterly planning/ });
          await row.click({ timeout: 15000 });
          const sheet = page.getByRole("dialog", { name: "Quarterly planning" });
          await sheet.waitFor();
          const text = await sheet.textContent();
          for (const words of [
            "Tue 8 Dec, 14:00 – 15:30",
            "Times in Europe/Berlin",
            "Berlin office, 3rd floor",
            "Room Lovelace, Projector",
            "Guests (5)",
            "Accepted (2)",
            "Maybe (1)",
            "No answer yet (1)",
            "Declined (1)",
            "Bob Builder bob@example.com · optional",
            "<b>bold?</b>",
          ])
            if (!text.includes(words)) failures.push(`${where} sidebar: the sheet lacks ${words}`);
          assert.equal(await sheet.getByRole("button", { name: "Join Google Meet" }).count(), 1, where);
          assert.equal(await sheet.getByRole("button", { name: "Open in Google Calendar" }).count(), 1, where);
          assert.equal(await sheet.locator("b").count(), 0, `${where}: the agenda drew markup`);
          assert.equal(
            await sheet.getByRole("link", { name: "https://docs.example.com/q4" }).getAttribute("href"),
            "https://docs.example.com/q4",
          );
          const box = await sheet.boundingBox();
          const area = await panel.boundingBox();
          assert.ok(
            box && area && Math.abs(box.width - area.width) < 2,
            `${where}: the sheet does not cover the panel`,
          );
          const ids = await audit(page, sheet);
          if (ids.length) failures.push(`${where} sidebar: ${ids.join(" | ")}`);
          if (shots) await page.screenshot({ path: `${shots}/${engineName}-${viewName}-${mode}-sidebar.png` });
          // Escape closes it; the focus is back on the row.
          await page.keyboard.press("Escape");
          await sheet.waitFor({ state: "detached" });
          // The row itself, not just any element holding its text: the body does while the sheet is gone and the row's
          // focus is still a frame away, and that late focus would take the next row's Enter (CI flake, 0.9.83).
          await page.waitForFunction((element) => document.activeElement === element, await row.elementHandle());
          // Enter on the private row: what the calendar did not share is said, not left blank.
          await panel.getByRole("button", { name: /One to one/ }).focus();
          await page.keyboard.press("Enter");
          const quiet = page.getByRole("dialog", { name: "One to one" });
          await quiet.waitFor();
          const withheld = await quiet
            .locator("[data-withheld]")
            .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-withheld")));
          assert.deepEqual(withheld, ["rooms", "attendees", "description"], where);
          assert.match(await quiet.textContent(), /Private/);
          await quiet.getByRole("button", { name: "Close details" }).click();
          await quiet.waitFor({ state: "detached" });

          // The Mac menu bar window's page: the same details, in its column.
          await page.setViewportSize({ width: 650, height: viewport.height });
          await page.goto(
            `http://127.0.0.1:${address.port}/e2e/meeting-cards.html?surface=window&mode=${mode}&width=650`,
          );
          // The meetings read grows the card above the agenda from its loading line. Wait for that card before aiming.
          await page.getByText("Nothing until the end of tomorrow.", { exact: true }).waitFor();
          await page.getByRole("button", { name: /Quarterly planning/ }).click({ timeout: 15000 });
          const inline = page.getByRole("dialog", { name: "Quarterly planning" });
          await inline.waitFor();
          assert.match(await inline.textContent(), /Guests \(5\)/);
          const windowIds = await audit(page, inline);
          if (windowIds.length) failures.push(`${where} window: ${windowIds.join(" | ")}`);
          if (shots)
            await page.screenshot({ path: `${shots}/${engineName}-${viewName}-${mode}-window.png`, fullPage: true });
          await page.keyboard.press("Escape");
          await inline.waitFor({ state: "detached" });
          if (viewName === "desktop" && mode === "light") await pressDuringMeetingsRead(page, where, inline);
          if (pageErrors.length) failures.push(`${where}: page errors ${pageErrors.join(";")}`);
          results.push(where);
          await context.close();
        }
      }
    } finally {
      await browser.close();
    }
  }
  console.log(JSON.stringify({ runs: results.length, failures }));
  assert.deepEqual(failures, []);
} finally {
  await server.close();
}
