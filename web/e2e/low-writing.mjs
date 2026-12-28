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

/** The app with Helmi's chat open, on a phone of this size; `first` sets up what else hz answers. */
async function chatOn(width, height, first = async () => {}) {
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
  await first(page);
  const start = new URL(url);
  start.searchParams.set("chat", ID);
  await openAppWithSetupClosed(page, start);
  const field = heinzelComposer(page);
  await field.waitFor();
  return { page, field };
}

const SIZES = [
  [844, 390],
  [667, 375],
];

try {
  for (const [width, height] of SIZES)
    for (const kind of ["safari", "app"]) {
      const name = `${width}x${height} ${kind}`;
      const { page, field } = await chatOn(width, height);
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

  // What stands above the field may come once the keyboard is open: hz's answer about the AI takes longer on a busy Mac,
  // and a picture is pasted while one writes. The field stays whole, and what came can be read above it.
  for (const [width, height] of SIZES) {
    const name = `${width}x${height} late`;
    let answer;
    const answered = new Promise((resolve) => {
      answer = resolve;
    });
    const { page, field } = await chatOn(width, height, async (page) => {
      await page.route(/\/api\/heinzel\/level(\?|$)/, async (route) => {
        await answered;
        const problem = "Claude Code is not signed in.";
        const chosen = { level: "auto", provider: null, model: null, runs_as: null, problem };
        await route.fulfill({ json: { session_id: ID, profile_revision: 1, ...chosen } });
      });
      const claude = { name: "claude-code", title: "Claude Code", status: "not signed in", fix: "claude login" };
      const options = [{ ...claude, heinzels: true, key: null, plugin: null, models: [], in_use: true }];
      await page.route(/\/api\/ai\/access\/list(\?|$)/, (route) =>
        route.fulfill({ json: { selected: "claude-code", options } }),
      );
      await page.route(/\/api\/heinzel\/file-add(\?|$)/, (route) =>
        route.fulfill({ status: 400, json: { error: "This picture can't be opened." } }),
      );
    });
    await field.tap();
    await visual(page, KEYBOARD.safari);
    await field.pressSequentially("On my way");
    const inView = async (what, words) => {
      await page.locator(what).waitFor();
      await page.waitForTimeout(700);
      await page.screenshot({
        path: join(shots, `low-writing-${engine}-${width}-late-${words.replaceAll(" ", "-")}.png`),
      });
      const { field, typed, focused } = await seen(page);
      const read = await page.locator(what).evaluate((element) => {
        const { left, top } = element.getBoundingClientRect();
        return element.contains(document.elementFromPoint(left + 20, top + 20));
      });
      assert.deepEqual(
        { field, typed, focused, read },
        { field: true, typed: "On my way", focused: true, read: true },
        `${name}: the field under ${words}`,
      );
    };
    await page.locator("[data-chat-foot] input[type=file]").setInputFiles({
      name: "garden.png",
      mimeType: "image/png",
      buffer: Buffer.from("no picture"),
    });
    await inView("[data-thing=refused]", "a picture");
    await page.getByRole("button", { name: "Take out garden.png" }).click();
    await page.locator("[data-thing]").waitFor({ state: "detached" });
    answer();
    await inView("[data-wrong-ai]", "a sign-in");
    result.cases.push({ width, height, kind: "late" });
    await page.close();
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
