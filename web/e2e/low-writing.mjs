// Writing in the chat on a phone in landscape: with the keyboard open the message field and the last lines above it are
// in view; closed again, everything is where it was. A phone's chat has the whole screen: the page's bars are away. Two kinds of keyboard: Safari's shrinks only
// the visual viewport; the iPhone app's shrinks the page itself, and a bar with arrows and a tick stands on it.
// Usage: node e2e/low-writing.mjs URL SCREENSHOT_DIR chromium|webkit
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { asksNothing, heinzelComposer, openAppWithSetupClosed } from "./chat-ready.mjs";

const [url, shots, engine = "chromium"] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
const KEYBOARD = { safari: 210, app: 265 };
const ID = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-12-23T09:00:00Z";
const messages = Array.from({ length: 24 }, (_, index) => ({
  id: `m${index}`,
  seq: index + 1,
  role: index % 2 ? "assistant" : "user",
  text: index === 23 ? "The last line" : `Line ${index}`,
  at,
  status: "completed",
  turn_id: `t${index}`,
}));

const browser = await (engine === "webkit" ? webkit : chromium).launch();
const result = { engine, cases: [] };

/** What a person sees: the parts that are really there, not covered and not cut. */
const seen = (page) =>
  page.evaluate(() => {
    const shown = window.visualViewport.height;
    const inside = (element, whole = true) => {
      if (!element) return false;
      const box = element.getBoundingClientRect();
      if (!box.height || box.bottom > shown + 1 || (whole && box.top < -1)) return false;
      const hit = document.elementFromPoint(box.left + Math.min(20, box.width / 2), box.bottom - box.height / 2);
      return element.contains(hit) || hit?.contains(element) === true;
    };
    const height = (selector) => document.querySelector(selector)?.getBoundingClientRect().height ?? 0;
    const field = document.querySelector(".chat-panel-composer textarea");
    const send = [...document.querySelectorAll("[data-chat-field] button")].find((b) => b.ariaLabel === "Send");
    const last = [...document.querySelectorAll("[data-message-speaker] p")].find(
      (line) => line.textContent === "The last line",
    );
    return {
      field: inside(field),
      send: inside(send),
      last: inside(last),
      chat: last?.closest(".overflow-y-auto")?.clientHeight ?? 0,
      bars: height(".workspace-topbar") + height(".workspace-footer") + height(".workspace-tabs"),
      typed: field?.value,
      focused: document.activeElement === field,
    };
  });

/** Safari's keyboard: the page keeps its size and only the visual viewport shrinks. */
const visual = (page, keyboard) =>
  page.evaluate((keyboard) => {
    const viewport = Object.assign(new EventTarget(), {
      width: innerWidth,
      height: innerHeight - keyboard,
      offsetLeft: 0,
      offsetTop: 0,
      scale: 1,
    });
    Object.defineProperty(window, "visualViewport", { configurable: true, value: viewport });
    window.dispatchEvent(new Event("resize"));
  }, keyboard);

try {
  for (const [width, height] of [
    [844, 390],
    [667, 375],
  ])
    for (const kind of ["safari", "app"]) {
      const name = `${width}x${height} ${kind}`;
      const page = await browser.newPage({
        viewport: { width, height },
        isMobile: true,
        hasTouch: true,
        serviceWorkers: "block",
      });
      await page.route(/\/api\/heinzel\/sessions(\?|$)/, (route) =>
        route.fulfill({
          json: { sessions: [{ session_id: ID, name: "Helmi", state: "awake", last_seq: 24, updated_at: at }] },
        }),
      );
      await page.route(/\/api\/heinzel\/(tool-activity|input-snapshot-history)(\?|$)/, (route) =>
        route.fulfill({ json: { session_id: ID, items: [] } }),
      );
      await page.route(/\/api\/heinzel\/session(\?|$)/, (route) =>
        route.fulfill({
          json: { session_id: ID, heinzel_id: ID, name: "Helmi", state: "awake", messages, has_more: false },
        }),
      );
      await asksNothing(page, ID);
      const start = new URL(url);
      start.searchParams.set("chat", ID);
      await openAppWithSetupClosed(page, start);
      const field = heinzelComposer(page);
      await field.waitFor();
      const keyboard = async (open) => {
        if (kind === "safari") await visual(page, open ? KEYBOARD.safari : 0);
        else await page.setViewportSize({ width, height: open ? height - KEYBOARD.app : height });
        await page.waitForTimeout(700); // both layouts and the lingering bars have settled
      };
      await field.tap();
      const before = await seen(page);
      const whole = { field: true, send: true, last: true, bars: 0 };
      assert.deepEqual(
        { field: before.field, send: before.send, last: before.last, bars: before.bars },
        whole,
        `${name}: before ${JSON.stringify(before)}`,
      );

      await keyboard(true);
      await field.pressSequentially("On my way");
      const open = await seen(page);
      await page.screenshot({ path: join(shots, `low-writing-${engine}-${width}-${kind}.png`) });
      assert.deepEqual(
        { ...open, chat: open.chat >= 48 },
        { field: true, send: true, last: true, chat: true, bars: 0, typed: "On my way", focused: true },
        `${name}: ${JSON.stringify(open)}`,
      );

      await keyboard(false);
      const after = await seen(page);
      assert.deepEqual({ ...after, typed: "" }, { ...before, focused: after.focused }, `${name}: all is where it was`);
      assert.equal(after.typed, "On my way", name);
      result.cases.push({ width, height, kind });
      await page.close();
    }
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
