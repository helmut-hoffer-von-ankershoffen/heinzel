import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import axe from "axe-core";
import { chromium, webkit } from "playwright-core";

// The cards the server answers with: the shared "meeting now, one next" fixture, carrying this journey's two meetings.
const FIXTURE = JSON.parse(
  await readFile(new URL("../../tests/fixtures/meetings/now-on-time-then.json", import.meta.url), "utf8"),
).expected;
// Working locations of every type (the office one listed by two calendars) and colored events, as the server's tests
// pin them. This journey's Today is the fixture's Monday; its later days move three days back, before Today, since a
// later day would push Today out of the scrolled list: the office to Saturday, the named place to yesterday.
const back = (moment) => new Date(Date.parse(moment) - 3 * 86400000).toISOString();
const PLACES = JSON.parse(
  await readFile(new URL("../../tests/fixtures/calendar/working-location-week.json", import.meta.url), "utf8"),
)
  .week.events.filter((event) => event.kind === "working_location" || event.color)
  .map((event) =>
    event.start.startsWith("2026-11-16") ? event : { ...event, start: back(event.start), end: back(event.end) },
  );

const [url, shots] = process.argv.slice(2);
await mkdir(shots, { recursive: true });
for (const [name, engine] of [
  ["chromium", chromium],
  ["webkit", webkit],
]) {
  const browser = await engine.launch({ headless: true });
  try {
    for (const [size, viewport] of [
      ["phone", { width: 375, height: 812 }],
      ["desktop", { width: 1280, height: 800 }],
    ]) {
      const context = await browser.newContext({ viewport, timezoneId: "UTC", serviceWorkers: "block" });
      const page = await context.newPage();
      let served = 0;
      const requests = [];
      page.on("request", (request) => {
        if (request.url().includes("/api/org/calendar")) requests.push(request.url());
      });
      let installs = 0;
      const placed = [];
      await page.route("**/api/stream/org/calendar-working-location*", async (route) => {
        assert.equal(route.request().method(), "POST");
        placed.push(route.request().postDataJSON());
        return route.fulfill({
          contentType: "text/event-stream",
          body: 'event: result\ndata: {"data":{}}\n\n',
        });
      });
      await page.route("**/api/org/calendar-reminders-status", (route) =>
        route.fulfill({ json: { enabled: true, service: "not installed" } }),
      );
      await page.route("**/api/stream/system/daemon/install*", (route) => {
        installs += 1;
        // `hz system daemon install` takes no confirm flag: the app's confirmation dialog is the consent.
        assert.equal(route.request().method(), "POST");
        return route.fulfill({
          contentType: "text/event-stream",
          body: 'event: result\ndata: {"data":"Installed. It starts within a few seconds."}\n\n',
        });
      });
      // This journey ends with Today: wall-clock midnight would add Tomorrow and split the running meeting.
      // Fix Date only, keeping animation and request timers real. Midnight grouping has its own model regression.
      const now = Date.UTC(2026, 10, 16, 12);
      await page.clock.setFixedTime(now);
      const current = {
        id: "a",
        title: "Standup with an exceptionally long meeting title that must not hide the ending time",
        start: new Date(now - 60000).toISOString(),
        end: new Date(now + 600000).toISOString(),
        all_day: false,
        conference_url: "https://meet.example/test",
        organizer: { name: "Ada Lovelace", email: "ada@example.com" },
        attendees: [{ name: "Ada Lovelace" }, { email: "bob@example.com" }],
      };
      const next = {
        id: "b",
        title: "Review with a very long title that must not hide the starting time",
        start: new Date(now + 1200000).toISOString(),
        end: new Date(now + 1800000).toISOString(),
        all_day: false,
      };
      const past = (id, days) => ({
        id,
        title: `Earlier meeting ${id}`,
        start: new Date(now - days * 86400000).toISOString(),
        end: new Date(now - days * 86400000 + 1800000).toISOString(),
        all_day: false,
      });
      // A whole-day entry of Today: it stays pinned under Today's header while the timed rows scroll beneath it.
      const holiday = {
        id: "h",
        title: "Company holiday",
        start: new Date(Date.UTC(2026, 10, 16)).toISOString(),
        end: new Date(Date.UTC(2026, 10, 17)).toISOString(),
        all_day: true,
      };
      // One entry of every other kind, yesterday (a later day would push Today out of the scrolled list): none of them
      // is a meeting, so none runs, counts down or offers Join.
      const day = Date.UTC(2026, 10, 15);
      const kind = (id, kind, title, start, end, all_day = false) => ({
        id,
        kind,
        title,
        start: new Date(day + start * 3600000).toISOString(),
        end: new Date(day + end * 3600000).toISOString(),
        all_day,
        conference_url: "https://meet.example/kind",
      });
      const kinds = [
        kind("where", "working_location", "Office \u00b7 Berlin", 0, 24, true),
        kind("ooo", "out_of_office", "Conference trip", 0, 24, true),
        kind("cake", "birthday", "Ada Lovelace", 0, 24, true),
        kind("focus", "focus_time", "Deep work", 8, 10),
        kind("todo", "task", "Send the report", 15, 15.5),
        kind("mail", "from_gmail", "Flight to Berlin", 17, 19),
      ];
      // Later meetings of Today, enough to scroll the list on both sizes so Today's header has to stick.
      const later = Array.from({ length: 12 }, (_, index) => ({
        id: `later${index}`,
        title: `Later meeting ${index + 1}`,
        start: new Date(now + (index + 1) * 3600000).toISOString(),
        end: new Date(now + (index + 1) * 3600000 + 1800000).toISOString(),
        all_day: false,
      }));
      const cards = structuredClone(FIXTURE);
      cards.now = new Date(now).toISOString();
      for (const [card, meeting] of [
        [cards.first, current],
        [cards.then, next],
      ])
        card.event = { ...card.event, ...meeting, attendees: [], rooms: [], withheld: [], description: null };
      await page.route("**/api/org/meetings", (route) => route.fulfill({ json: cards }));
      await page.route("**/api/org/agenda", (route) =>
        route.fulfill({ json: { current, next, problem: null, timezone: "UTC" } }),
      );
      await page.route(
        (candidate) => candidate.pathname === "/api/org/calendar",
        (route) => {
          served += 1;
          return route.fulfill({
            json: {
              since: new Date(now - 3 * 86400000).toISOString(),
              until: new Date(now + 4 * 86400000).toISOString(),
              timezone: "UTC",
              events: [past("two", 2), past("one", 1), holiday, current, next, ...later, ...kinds, ...PLACES],
              problem: null,
              fix: null,
              working_location_editable: true,
            },
          });
        },
      );
      // The sidebar opens on Today; this journey checks the days around it.
      await page.addInitScript(() => localStorage.setItem("hz.calendar.view", "week"));
      await page.goto(url);
      await page.locator("#splash").waitFor({ state: "hidden" });
      const footer = page.locator("footer");
      const button = footer.getByRole("button", {
        name: /^Calendar: In Standup with an exceptionally long .*min left.*, off$/,
      });
      await button.waitFor({ state: "visible" });
      const glyph = button.locator('svg[data-glyph="meeting"]');
      await glyph.waitFor({ state: "visible" });
      const box = await glyph.boundingBox();
      assert.ok(box && Math.abs(box.width - 24) < 0.5 && Math.abs(box.height - 24) < 0.5, "the glyph keeps 24px");
      assert.match(await glyph.locator("[data-label]").textContent(), /^\d+$/, "minutes left sit inside the ring");
      assert.doesNotMatch(await button.textContent(), /Standup|Review/, "meeting names stay inside the pane");
      await page.screenshot({ path: join(shots, `${name}-${size}-footer.png`) });
      await button.click({ timeout: 10000 });
      const summary = page.getByRole("region", { name: "Calendar summary", exact: true });
      await summary.waitFor({ state: "visible" });
      const text = await summary.textContent();
      assert.match(text, /Standup with an exceptionally long meeting title/);
      assert.match(text, /Review with a very long title/);
      const clock = (value) =>
        new Intl.DateTimeFormat("en-GB", {
          timeZone: "UTC",
          hour: "2-digit",
          minute: "2-digit",
          hourCycle: "h23",
        }).format(new Date(value));
      for (const value of [current.start, current.end, next.start, next.end])
        assert.ok(text.includes(clock(value)), "wrong meeting time");
      // No calendar write action exists yet, so the pane asks for no permission (565d800ff); the guidance it would
      // open stays reachable by its address.
      assert.equal(await summary.getByRole("link", { name: "Calendar permissions" }).count(), 0);
      await page.evaluate(() => {
        const url = new URL(window.location.href);
        url.searchParams.set("settings", "connectors");
        url.searchParams.set("calendarIntent", "write");
        window.history.pushState(window.history.state, "", url);
        window.dispatchEvent(new PopStateEvent("popstate", { state: window.history.state }));
      });
      const settings = page.getByRole("dialog", { name: "Settings" });
      const guidance = settings.getByRole("heading", { name: "Calendar write permissions" });
      await guidance.waitFor({ state: "visible" });
      assert.equal(new URL(page.url()).searchParams.get("calendarIntent"), "write");
      assert.equal(await guidance.evaluate((node) => node === document.activeElement), true);
      await settings.screenshot({ path: join(shots, `${name}-${size}-write-guidance.png`) });
      await page.goBack();
      await settings.waitFor({ state: "hidden" });
      if (!(await summary.isVisible())) await button.click();
      await summary.getByRole("button", { name: "Open calendar", exact: true }).click({ timeout: 10000 });
      const panel = page.getByRole("region", { name: "Calendar", exact: true });
      await page
        .getByRole("region", { name: "Calendar summary", exact: true })
        .waitFor({ state: "detached", timeout: 10000 });
      try {
        await panel
          .getByText("Review with a very long title that must not hide the starting time", { exact: true })
          .first()
          .waitFor({ timeout: 10000 });
      } catch (error) {
        await page.screenshot({ path: join(shots, `${name}-${size}-panel-failed.png`) });
        throw new Error(
          `${name}/${size}: served=${served}, requests=${requests.join(",")}; ${await page.getByRole("region", { name: "Calendar", exact: true }).textContent()}; ${error}`,
        );
      }
      assert.ok(
        await panel.evaluate((element) => element.scrollWidth <= element.clientWidth + 1),
        "calendar panel overflows",
      );
      // Day-grouped agenda: two past days above Today, Today in view on open, headers sticky, and a band without controls.
      // The cards above the agenda have their own headings; the days are the uppercase ones.
      const headings = panel.locator("div.overflow-y-auto h3.uppercase");
      assert.ok((await headings.count()) >= 3, `${name}/${size}: expected two past days and Today`);
      const todayHeader = panel.getByRole("heading", { name: /^Today/ });
      const scroller = panel.locator("div.overflow-y-auto");
      const inView = (header) =>
        header.evaluate((element) => {
          const own = element.getBoundingClientRect();
          const box = element.closest("div.overflow-y-auto").getBoundingClientRect();
          return own.top >= box.top - 1 && own.bottom <= box.bottom + 1;
        });
      for (let attempt = 0; attempt < 50 && !(await inView(todayHeader)); attempt++) await page.waitForTimeout(100);
      assert.ok(await inView(todayHeader), `${name}/${size}: the Today header is not in view after opening`);
      // Each day's header and its all-day rows are one sticky block, bounded by the day's section.
      for (const heading of await headings.all()) {
        assert.equal(
          await heading.evaluate((element) => getComputedStyle(element.parentElement).position),
          "sticky",
          `${name}/${size}: ${await heading.evaluate((element) => element.outerHTML.slice(0, 300))}`,
        );
      }
      // Scroll Today's last row to the bottom edge (the glance cards below the agenda would take Today out of view).
      await todayHeader.evaluate((element) => {
        const box = element.closest("[data-calendar-scroll]");
        box.scrollTop += element.closest("section").getBoundingClientRect().bottom - box.getBoundingClientRect().bottom;
      });
      assert.ok(await inView(todayHeader), `${name}/${size}: the Today header left the view while scrolling`);
      // The stuck block starts at the scroller's top edge and covers it: no strip above it where scrolled rows show.
      const cover = await todayHeader.evaluate((element) => {
        const pinned = element.closest("[data-day-pinned]");
        const box = element.closest("[data-calendar-scroll]").getBoundingClientRect();
        const hit = document.elementFromPoint(box.left + box.width / 2, box.top + 1);
        return { pinned: pinned.getBoundingClientRect().top, scroller: box.top, covered: pinned.contains(hit) };
      });
      assert.ok(
        Math.abs(cover.pinned - cover.scroller) < 0.5,
        `${name}/${size}: Today's header sticks off the top ${JSON.stringify(cover)}`,
      );
      assert.ok(cover.covered, `${name}/${size}: a scrolled row shows above Today's stuck header`);
      const holidayRow = panel.getByRole("button", { name: /All day\s*Company holiday/ });
      assert.ok(await inView(holidayRow), `${name}/${size}: Today's all-day row left the view while scrolling`);
      assert.ok(
        await holidayRow.evaluate((element) => element.closest("[data-day-pinned]")?.querySelector("h3")?.textContent),
        `${name}/${size}: Today's all-day row is not pinned with its header`,
      );
      await scroller.evaluate((element) => {
        element.scrollTop = 0;
      });
      const band = panel.getByText("Meeting reminders need the background service on this computer.", { exact: true });
      await band.waitFor();
      assert.equal(await band.locator("a, button").count(), 0, "the reminder band holds a control");
      // The day is a region named by its header; the Agenda region around all days holds that header too.
      const yesterday = panel.getByRole("region", { name: /^Yesterday/ });
      const yesterdayText = await yesterday.textContent();
      for (const words of [
        "Working location: Office \u00b7 Berlin",
        "Out of office",
        "Birthday",
        "Focus time",
        "Due 15:00",
      ])
        assert.ok(yesterdayText.includes(words), `${name}/${size}: yesterday lacks ${words}: ${yesterdayText}`);
      assert.equal(await yesterday.getByRole("link", { name: /^Join/ }).count(), 1, "only the mail event offers Join");
      // A working location is one marker in its day's header, however many calendars list it, and never a row.
      const saturday = panel.getByRole("region", { name: /14 Nov/ });
      assert.deepEqual(await saturday.locator("[data-place]").allTextContents(), [
        "Working location: Berlin-Germany (Office)",
      ]);
      assert.equal(await saturday.getByText("All day", { exact: true }).count(), 0, "a working location became a row");
      assert.deepEqual(await todayHeader.locator('[data-place="home"]').allTextContents(), ["Working location: Home"]);
      // Yesterday has two places: one from a connector without the structured field (its title), and a named one.
      assert.deepEqual(await yesterday.locator('[data-place="custom"]').allTextContents(), [
        "Working location: Office \u00b7 Berlin",
        "Working location: City library",
      ]);
      // A colored event carries a ringed dot in its color; the title keeps the theme's text color.
      const sage = panel.getByRole("img", { name: "Color: Sage" });
      assert.equal(await sage.count(), 1);
      assert.equal(
        await sage.evaluate((dot) => getComputedStyle(dot).backgroundColor),
        "rgb(51, 182, 121)",
        "the dot shows the event's color",
      );
      await page.evaluate(axe.source);
      const violations = await panel.evaluate(async (element) =>
        (
          await window.axe.run(element, {
            runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
          })
        ).violations.map((v) => v.id),
      );
      assert.deepEqual(violations, []);
      await page.screenshot({ path: join(shots, `${name}-${size}.png`) });
      // The connector declares the edit: the marker opens a form that sets one day's place through it.
      await saturday.getByRole("button", { name: /^Change your working location for .*14 Nov/ }).click();
      const editor = panel.getByRole("form", { name: /^Working location for .*14 Nov/ });
      await editor.waitFor();
      await editor.getByRole("radio", { name: "Home" }).click();
      const editorViolations = await editor.evaluate(async (element) =>
        (
          await window.axe.run(element, {
            runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
          })
        ).violations.map((v) => v.id),
      );
      assert.deepEqual(editorViolations, []);
      await page.screenshot({ path: join(shots, `${name}-${size}-working-location.png`) });
      await editor.getByRole("button", { name: "Save" }).click();
      await editor.waitFor({ state: "detached" });
      assert.deepEqual(placed, [{ day: "2026-11-14", type: "home", label: null }]);
      // The detail view is gone: the card itself carries the join link and the people.
      await panel.getByRole("link", { name: /^Join/ }).first().waitFor({ timeout: 10000 });
      await page.screenshot({ path: join(shots, `${name}-${size}-detail.png`) });
      assert.ok(!(await panel.textContent()).includes("hz org"), "setup exposed a terminal command");
      const lingering = await page.getByRole("region", { name: "Calendar summary", exact: true }).count();
      assert.equal(
        lingering,
        0,
        `${name}/${size}: the footer pane is still open; focus=${await page.evaluate(() => document.activeElement?.outerHTML.slice(0, 160))}`,
      );
      const turnOn = panel
        .getByRole("group", { name: "Actions" })
        .getByRole("button", { name: "Turn on background service" });
      // The row keeps the lead and the icons on one line at any width; it shows the lead's words when it has room.
      const actions = panel.getByRole("group", { name: "Actions" });
      const tops = await actions.evaluate((row) =>
        [...row.querySelectorAll("[data-pane-action]")].map((action) => Math.round(action.getBoundingClientRect().top)),
      );
      assert.ok(tops.length > 0 && tops.every((top) => top === tops[0]), `${name}/${size}: the actions wrap ${tops}`);
      await turnOn.click();
      const confirmation = page.locator("[data-operation]");
      await confirmation.waitFor({ state: "visible" });
      assert.match(await confirmation.textContent(), /Starts at sign-in/);
      assert.match(await confirmation.textContent(), /reminders too/);
      assert.equal(installs, 0);
      await page.screenshot({ path: join(shots, `${name}-${size}-setup.png`) });
      await confirmation.getByRole("button", { name: "Cancel" }).click();
      assert.equal(installs, 0);
      await panel.getByRole("button", { name: "Turn on background service" }).click();
      await confirmation.getByRole("button", { name: "Install background service" }).click();
      await confirmation.getByText("Installed. It starts within a few seconds.", { exact: true }).waitFor();
      assert.equal(installs, 1);
      await context.close();
    }
  } finally {
    await browser.close();
  }
}
console.log(JSON.stringify({ calendar: "chromium and webkit, phone and desktop" }));
