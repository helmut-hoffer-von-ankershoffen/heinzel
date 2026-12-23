// Mute in the calendar on a 320 px phone with the on-screen keyboard open (bead rzzjd): the countdown's Mute and the
// bar's Mute can be scrolled to and pressed. The keyboard shrinks only the visual viewport, as Safari's does.
// Usage: node e2e/calendar-keyboard.mjs URL SCREENSHOT_DIR chromium|webkit
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";

const [url, shots, engine = "chromium"] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
// A running meeting with a countdown, as the server's fixtures pin it.
const cards = JSON.parse(
  readFileSync(new URL("../../tests/fixtures/meetings/now-on-time-then.json", import.meta.url), "utf8"),
).expected;
const now = Date.parse(cards.now);
const browser = await (engine === "webkit" ? webkit : chromium).launch();
const result = { engine, cases: 0 };
try {
  for (const [width, height] of [
    [320, 568],
    [320, 480],
  ]) {
    const name = `${engine} ${width} x ${height}`;
    const page = await browser.newPage({
      viewport: { width, height },
      isMobile: true,
      hasTouch: true,
      serviceWorkers: "block",
    });
    await page.clock.setFixedTime(now);
    await page.route("**/api/org/meetings", (route) => route.fulfill({ json: cards }));
    await page.route("**/api/org/calendar-reminders-status", (route) =>
      route.fulfill({ json: { enabled: true, service: "running", owner: "daemon" } }),
    );
    await page.route(/\/api\/org\/calendar(\?|$)/, (route) =>
      route.fulfill({
        json: {
          since: new Date(now - 3 * 86_400_000).toISOString(),
          until: new Date(now + 4 * 86_400_000).toISOString(),
          timezone: "UTC",
          events: [cards.first.event, cards.then.event],
          problem: null,
          fix: null,
        },
      }),
    );
    await openAppWithSetupClosed(page, new URL(url));
    await page.getByRole("button", { name: "Open calendar", exact: true }).first().click();
    const calendar = page.getByRole("tabpanel", { name: "Calendar" });
    await calendar.getByRole("button", { name: "Mute" }).first().waitFor();
    // The keyboard opens: only the visual viewport shrinks.
    await page.evaluate(() => {
      const viewport = Object.assign(new EventTarget(), {
        width: innerWidth,
        height: Math.max(240, innerHeight - 250),
        offsetLeft: 0,
        offsetTop: 0,
        scale: 1,
      });
      Object.defineProperty(window, "visualViewport", { configurable: true, value: viewport });
      window.dispatchEvent(new Event("resize"));
    });
    await page.waitForFunction(() => document.documentElement.dataset.keyboardOpen === "true");
    const mutes = calendar.getByRole("button", { name: "Mute" });
    for (let index = 0; index < (await mutes.count()); index++) {
      const where = `${name}, Mute ${index + 1}`;
      // What a person can do: scroll every scrolling ancestor to its end, then look where the button is.
      const seen = await mutes.nth(index).evaluate((button) => {
        for (let node = button.parentElement; node; node = node.parentElement) {
          const { overflowY } = getComputedStyle(node);
          if (/auto|scroll/.test(overflowY) && node.scrollHeight > node.clientHeight) {
            const box = button.getBoundingClientRect();
            const room = node.getBoundingClientRect();
            if (box.bottom > room.bottom || box.top < room.top) node.scrollTop += box.bottom - room.bottom;
          }
        }
        const box = button.getBoundingClientRect();
        const hit = document.elementFromPoint((box.left + box.right) / 2, (box.top + box.bottom) / 2);
        return {
          top: box.top,
          bottom: box.bottom,
          shown: window.visualViewport.height,
          free: button.contains(hit),
          hit: hit?.getAttribute("aria-label") ?? hit?.textContent?.slice(0, 30),
        };
      });
      assert.ok(
        seen.top >= 0 && seen.bottom <= seen.shown + 1 && seen.free,
        `${where} is out of reach ${JSON.stringify(seen)}`,
      );
      result.cases += 1;
    }
    assert.ok(result.cases > 0, `${name}: no Mute button`);
    await page.screenshot({ path: join(shots, `calendar-keyboard-${engine}-${width}x${height}.png`) });
    await page.close();
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
