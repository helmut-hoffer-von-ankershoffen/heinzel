// Writing in the chat on a phone in landscape: with the keyboard open the message field and the last lines above it are
// in view; closed again, everything is where it was. The footer returns when the keyboard closes. Safari's keyboard shrinks only
// the visual viewport; the iPhone app's shrinks the page itself, and a bar with arrows and a tick stands on it.
// Usage: node e2e/low-writing.mjs URL SCREENSHOT_DIR chromium|webkit
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { endsMoving } from "./at-rest.mjs";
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

const COMMAND = {
  ...{ kind: "command", id: "c-1", session_id: ID, heinzel: "Helmi", name: "Counts the books", command: "wc -l books" },
  ...{ folder: "", state: "running", background: true, network: false, started: at, until: null, ended: null },
  ...{ words: "", last: "Shelf 3" },
};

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
      bars: [height(".workspace-topbar"), height(".workspace-tabs")],
      footer: height(".workspace-footer"),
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

/** Open or close this kind of keyboard; both layouts and the lingering bars have settled when it returns. */
async function keyboardOf(page, kind, [width, height], open) {
  if (kind === "safari") await visual(page, open ? KEYBOARD.safari : 0);
  else await page.setViewportSize({ width, height: open ? height - KEYBOARD.app : height });
  await page.waitForTimeout(700);
}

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

/** Answers of hz that wait until the test lets each go: `late[path].resolve()`. `running()` is what runs right now. */
async function heldBack(page, running) {
  const late = {};
  const answer = async (path, json) => {
    if (path !== "ai/access/list") late[path] = Promise.withResolvers();
    await page.route(new RegExp(`/api/${path}(\\?|$)`), async (route) => {
      await late[path]?.promise;
      await route.fulfill({ json: json() });
    });
  };
  const chosen = { level: "auto", provider: null, model: null, runs_as: null };
  const problem = "Claude Code is not signed in.";
  await answer("heinzel/level", () => ({ session_id: ID, profile_revision: 1, ...chosen, problem }));
  await answer("heinzel/commands", () => ({ able: true, why: "", running: running(), ended: [] }));
  await answer("heinzel/todo", () => ({ session_id: ID, items: [{ what: "Pack the books", state: "doing" }] }));
  const claude = { name: "claude-code", title: "Claude Code", status: "not signed in", fix: "claude login" };
  const options = [{ ...claude, heinzels: true, key: null, plugin: null, models: [], in_use: true }];
  await answer("ai/access/list", () => ({ selected: "claude-code", options }));
  return late;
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
      const keyboard = (open) => keyboardOf(page, kind, [width, height], open);
      await field.tap();
      await endsMoving(page);
      const before = await seen(page);
      const whole = { field: true, send: true, last: true, bars: [48, 33], footer: 48 };
      assert.deepEqual(
        { field: before.field, send: before.send, last: before.last, bars: before.bars, footer: before.footer },
        whole,
        `${name}: before ${JSON.stringify(before)}`,
      );

      await keyboard(true);
      await field.pressSequentially("On my way");
      const open = await seen(page);
      await page.screenshot({ path: join(shots, `low-writing-${engine}-${width}-${kind}.png`) });
      assert.deepEqual(
        { ...open, chat: open.chat >= 48 },
        { field: true, send: true, last: true, chat: true, bars: [0, 0], footer: 0, typed: "On my way", focused: true },
        `${name}: ${JSON.stringify(open)}`,
      );

      await keyboard(false);
      await endsMoving(page);
      const after = await seen(page);
      assert.deepEqual({ ...after, typed: "" }, { ...before, focused: after.focused }, `${name}: all is where it was`);
      assert.equal(after.typed, "On my way", name);
      result.cases.push({ width, height, kind });
      await page.close();
    }

  // What stands above the field may come once the keyboard is open: a picture is pasted while one writes, a command
  // begins, and hz's answers about the AI and the checklist take longer on a busy Mac. The field and Send stay whole.
  for (const [width, height] of SIZES)
    for (const kind of ["safari", "app"]) {
      const name = `${width}x${height} ${kind} late`;
      let late;
      let running = [COMMAND];
      const { page, field } = await chatOn(width, height, async (page) => {
        late = await heldBack(page, () => running);
        await page.route(/\/api\/heinzel\/file-add(\?|$)/, (route) =>
          route.fulfill({ status: 400, json: { error: "This picture can't be opened." } }),
        );
      });
      await field.tap();
      await keyboardOf(page, kind, [width, height], true);
      await field.pressSequentially("On my way");
      /** The field below `what`, whose first line can be read where there is room: above the app's keyboard is none. */
      const inView = async (what, words, read = kind === "safari") => {
        await page.locator(what).waitFor({ state: "attached" });
        await page.waitForTimeout(700);
        const picture = `low-writing-${engine}-${width}-${kind}-late-${words.replaceAll(" ", "-")}.png`;
        await page.screenshot({ path: join(shots, picture) });
        const { field, send, typed, focused } = await seen(page);
        const first = await page.locator(what).evaluate((element) => {
          const { left, top } = element.getBoundingClientRect();
          return element.contains(document.elementFromPoint(left + 20, top + 15));
        });
        assert.deepEqual(
          { field, send, typed, focused, read: first || !read },
          { field: true, send: true, typed: "On my way", focused: true, read: true },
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
      late["heinzel/commands"].resolve();
      const works = "[data-chat-foot] [aria-label='What Helmi has going on']";
      await inView(works, "a running command");
      late["heinzel/level"].resolve();
      await inView("[data-wrong-ai]", "a sign-in and a running command");
      running = [];
      await page.locator(works).waitFor({ state: "detached" });
      await inView("[data-wrong-ai]", "a sign-in");
      late["heinzel/todo"].resolve();
      await inView("[data-chat-foot] [aria-label='What Helmi has to do']", "a checklist and a sign-in", false);
      result.cases.push({ width, height, kind: `${kind} late` });
      await page.close();
    }
  // The same with a connector picked for the message, whose line stands in the field, and everything at once.
  for (const [width, height] of SIZES)
    for (const kind of ["safari", "app"]) {
      let late;
      const { page, field } = await chatOn(width, height, async (page) => {
        late = await heldBack(page, () => [COMMAND]);
        const calendar = {
          place: "known:calendar",
          name: "Calendar",
          about: "Reads your calendar.",
          letter: "C",
          why: "",
        };
        const never = { since: null, signing_in: null, yes_as: null, last_used: null, last_fault: null, picture: null };
        const ready = { state: "ready", source: "known", account: "", by_itself: "no", tools: 4, off_here: false };
        await page.route(/\/api\/heinzel\/tool-places(\?|$)/, (route) =>
          route.fulfill({
            json: { places: [{ ...calendar, ...never, ...ready }], hidden: [], machine: "Pat's Mac mini", here: true },
          }),
        );
      });
      await page.getByRole("button", { name: "Add files, photos or connectors" }).tap();
      await page.getByRole("menuitem", { name: "Connectors" }).tap();
      await page.locator("[data-place-pick]").tap();
      await page.getByText("with Calendar").waitFor();
      await field.tap();
      await keyboardOf(page, kind, [width, height], true);
      await field.pressSequentially("On my way");
      for (const [path, what] of [
        ["heinzel/commands", "[aria-label='What Helmi has going on']"],
        ["heinzel/todo", "[aria-label='What Helmi has to do']"],
        ["heinzel/level", "[data-wrong-ai]"],
      ]) {
        late[path].resolve();
        await page.locator(`[data-chat-foot] ${what}`).waitFor({ state: "attached" });
      }
      await page.waitForTimeout(700);
      await page.screenshot({ path: join(shots, `low-writing-${engine}-${width}-${kind}-connector.png`) });
      const { field: whole, send, typed, focused } = await seen(page);
      const framed = await field.evaluate((words) => {
        const frame = words.closest("[data-chat-field]").getBoundingClientRect();
        return frame.bottom >= words.getBoundingClientRect().bottom;
      });
      assert.deepEqual(
        { field: whole, send, typed, focused, framed },
        { field: true, send: true, typed: "On my way", focused: true, framed: true },
        `${width}x${height} ${kind}: the field with a connector, under all of them`,
      );
      result.cases.push({ width, height, kind: `${kind} connector` });
      await page.close();
    }
  // The same with what stood there before: the open list of what runs, and an older message that waits.
  for (const [width, height] of SIZES)
    for (const kind of ["safari", "app"]) {
      const { page, field } = await chatOn(width, height, async (page) => {
        const running = [1, 2, 3, 4].map((shelf) => ({ ...COMMAND, id: `c-${shelf}`, name: `Counts shelf ${shelf}` }));
        await page.route(/\/api\/heinzel\/commands(\?|$)/, (route) =>
          route.fulfill({ json: { able: true, why: "", running, ended: [] } }),
        );
        const older = { id: "older", at, text: "Are the books on the upper shelf counted as well?", origin: "daemon" };
        const talk = { session_id: ID, heinzel_id: ID, name: "Helmi", state: "awake", messages, has_more: true };
        await page.route(/\/api\/heinzel\/session(\?|$)/, (route) =>
          route.fulfill({ json: { ...talk, queue_head: older } }),
        );
        // Nobody works on it: while an answer is worked on, its own line in the chat opens to that list.
        const turn = { status: "unresolved", running: false, doing: "", step: 0, tools: 0, seconds: 0 };
        await page.route(/\/api\/heinzel\/chat-turn-state(\?|$)/, (route) =>
          route.fulfill({ json: { session_id: ID, request_id: "older", ...turn, stopping: false, turn_id: "t99" } }),
        );
      });
      await page.getByRole("region", { name: "An earlier message without an answer" }).waitFor();
      await page.getByRole("button", { name: "Helmi is running 4 things" }).press("Enter");
      await page.locator("[data-at-work]").nth(3).waitFor();
      await field.tap();
      await keyboardOf(page, kind, [width, height], true);
      await field.pressSequentially("On my way");
      await page.screenshot({ path: join(shots, `low-writing-${engine}-${width}-${kind}-full.png`) });
      const { field: whole, send, typed, focused } = await seen(page);
      assert.deepEqual(
        { field: whole, send, typed, focused },
        { field: true, send: true, typed: "On my way", focused: true },
        `${width}x${height} ${kind}: the field under an open list and an older message`,
      );
      result.cases.push({ width, height, kind: `${kind} full` });
      await page.close();
    }
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
