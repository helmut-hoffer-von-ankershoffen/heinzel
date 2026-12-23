// After typing the page stands exactly where it stood before the keyboard came: on a phone and a tablet, upright and in
// landscape, at the chat or a little above it, and at the chat too when the device was turned meanwhile. Two kinds of
// keyboard: Safari's shrinks only the visual viewport; the app's shrinks the page itself and goes in two steps. A phone's
// tick takes the focus from the field, a tablet's key to hide the keyboard leaves it there. And whoever scrolls while the
// keyboard goes is never thrown back.
// Usage: node e2e/keyboard-place.mjs URL SCREENSHOT_DIR chromium|webkit
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [url, shots, engine = "chromium"] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
const ID = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-12-23T09:00:00Z";
/** The room the app's page has, what its keyboard takes, and what comes back only in the second step. */
const ROOMS = {
  "phone upright": { width: 402, height: 778, keyboard: 362, late: 34 },
  "phone landscape": { width: 750, height: 382, keyboard: 268, late: 44 },
  "tablet upright": { width: 834, height: 1150, keyboard: 400, late: 20 },
};

/** Held how, with which keyboard, how far above the chat the page stands, and a finger on the chat as it comes. */
const TYPED = [
  ["phone upright", "app", 0],
  ["phone upright", "app", 24],
  ["phone upright", "safari", 0],
  ["phone landscape", "app", 0],
  ["phone landscape", "safari", 24],
  ["tablet upright", "app", 24],
  ["phone upright", "app", 24, true],
  ["phone landscape", "safari", 24, true],
];
/** Turned with which keyboard open, and whether the focus leaves the field with it. Each begins where the last ended. */
const TURNED = [
  ["phone upright", "phone landscape", "app", true],
  ["phone landscape", "phone upright", "app", false],
  ["phone upright", "phone landscape", "safari", false],
  ["phone landscape", "phone upright", "safari", true],
];

const browser = await (engine === "webkit" ? webkit : chromium).launch();

/**
 * Where the page stands (window, scrolled workspace, panel, message field) once it has stood still for five frames: two
 * more than the page takes to answer a change of its room.
 */
const place = (page) =>
  page.evaluate(
    (limit) =>
      new Promise((resolve, reject) => {
        const box = (selector) => document.querySelector(selector).getBoundingClientRect();
        const round = (value) => Math.round(value);
        const end = performance.now() + limit;
        let last = "";
        let still = 0;
        const look = () => {
          const now = {
            window: round(scrollY),
            scroll: round(document.querySelector(".workspace-scroll").scrollTop),
            panel: round(box(".workspace-panel").top),
            field: round(box(".chat-panel-composer textarea").bottom),
            footer: round(box(".workspace-footer").top),
          };
          const said = JSON.stringify(now);
          still = said === last ? still + 1 : 0;
          last = said;
          if (still === 5) resolve(now);
          else if (performance.now() > end) reject(new Error(`the page does not come to rest: ${said}`));
          else requestAnimationFrame(look);
        };
        look();
      }),
    scaled(10_000),
  );

async function open() {
  const { width, height } = ROOMS["phone upright"];
  const page = await browser.newPage({
    viewport: { width, height },
    isMobile: true,
    hasTouch: true,
    reducedMotion: "reduce",
    serviceWorkers: "block",
  });
  // The part of the window a keyboard leaves in Safari.
  await page.addInitScript(() => {
    window.testKeyboard = 0;
    const viewport = Object.defineProperties(new EventTarget(), {
      width: { get: () => innerWidth },
      height: { get: () => innerHeight - window.testKeyboard },
      offsetLeft: { value: 0 },
      offsetTop: { value: 0 },
      scale: { value: 1 },
    });
    Object.defineProperty(window, "visualViewport", { configurable: true, value: viewport });
  });
  await page.route(/\/api\/heinzel\/sessions(\?|$)/, (route) =>
    route.fulfill({
      json: { sessions: [{ session_id: ID, name: "Helmi", state: "awake", last_seq: 0, updated_at: at }] },
    }),
  );
  await page.route(/\/api\/heinzel\/(tool-activity|input-snapshot-history)(\?|$)/, (route) =>
    route.fulfill({ json: { session_id: ID, items: [] } }),
  );
  await page.route(/\/api\/heinzel\/session(\?|$)/, (route) =>
    route.fulfill({
      json: { session_id: ID, heinzel_id: ID, name: "Helmi", state: "awake", messages: [], has_more: false },
    }),
  );
  const start = new URL(url);
  start.searchParams.set("chat", ID);
  await openAppWithSetupClosed(page, start);
  await heinzelComposer(page).waitFor();
  // A day with little on it: the page above the chat is shorter than the room, as on a real phone.
  await page.addStyleTag({
    content:
      '#content > * { display: none !important } #content::before { content: ""; display: block; height: 265px }',
  });
  // Desktop browsers hold what is in view when the page above it grows; Safari and the app on iOS do not.
  if (engine === "webkit") await page.addStyleTag({ content: "* { overflow-anchor: none !important }" });
  return page;
}

/** Hold the device as `name`, no keyboard open, and scroll to the chat or `above` it. */
async function stand(page, name, above = 0) {
  const { width, height } = ROOMS[name];
  await heinzelComposer(page).evaluate((field) => field.blur());
  await page.setViewportSize({ width, height });
  await place(page);
  await scrollTo(page, 100_000);
  if (above) await scrollTo(page, -above);
  return place(page);
}

/** Open or close the keyboard of a device held as `name`. */
async function keyboard(page, kind, name, up) {
  const { width, height, keyboard, late } = ROOMS[name];
  if (kind === "safari") {
    await page.evaluate(
      (taken) => {
        window.testKeyboard = taken;
        window.visualViewport.dispatchEvent(new Event("resize"));
      },
      up ? keyboard : 0,
    );
    if (page.viewportSize().width !== width) await page.setViewportSize({ width, height });
  } else if (up) await page.setViewportSize({ width, height: height - keyboard });
  else {
    await page.setViewportSize({ width, height: height - late });
    await place(page);
    await page.setViewportSize({ width, height });
  }
  return place(page);
}

/** A finger on what is in sight of the field. A press also ends the scroll that brought the chat into view. */
async function focus(page) {
  const { field, footer } = await place(page);
  await page.touchscreen.tap(200, Math.min(field, footer) - 20);
  await page.waitForFunction(() => document.activeElement?.matches(".chat-panel-composer textarea"));
}
/** Put the keyboard away: with a phone's tick, or with a tablet's key. */
async function hide(page, kind, name, tick = !name.startsWith("tablet")) {
  if (tick) await heinzelComposer(page).evaluate((field) => field.blur());
  return keyboard(page, kind, name, false);
}
/** A finger drags in the chat, which does not move the page, until the keyboard has taken its room. */
const dragInChat = (page) =>
  page.evaluate(() => {
    const box = document.querySelector(".workspace-scroll");
    const before = box.clientHeight;
    const move = () => {
      document.querySelector(".workspace-panel").dispatchEvent(new Event("touchmove", { bubbles: true }));
      if (box.clientHeight === before) requestAnimationFrame(move);
    };
    move();
  });
const scrollTo = (page, top) =>
  page.evaluate((top) => {
    const box = document.querySelector(".workspace-scroll");
    box.scrollTop = top < 0 ? box.scrollTop + top : top;
  }, top);

const wrong = [];
const check = (name, now, before) => {
  if (JSON.stringify(now) !== JSON.stringify(before)) wrong.push({ name, now, before });
};

/** A finger drags the page down, frame by frame, until told to stop: how far the page ever jumped the other way. */
const drag = (page) =>
  page.evaluate(
    () =>
      new Promise((resolve) => {
        const box = document.querySelector(".workspace-scroll");
        const panel = document.querySelector(".workspace-panel");
        const top = () => panel.getBoundingClientRect().top;
        let last = top();
        let back = 0;
        const move = () => {
          back = Math.max(back, last - top());
          if (window.testLifted) return resolve({ back: Math.round(back), left: box.scrollTop });
          panel.dispatchEvent(new Event("touchmove", { bubbles: true }));
          box.scrollTop -= 3;
          last = top();
          requestAnimationFrame(move);
        };
        move();
      }),
  );

try {
  const page = await open();
  const rest = {};
  for (const [name, kind, above, dragged] of TYPED) {
    const before = await stand(page, name, above);
    if (!above) {
      rest[name] = before;
      assert.ok(before.scroll > 0, `${name}: the chat below the page is in view ${JSON.stringify(before)}`);
      assert.ok(before.field <= before.footer, `${name}: and its field ${JSON.stringify(before)}`);
    }
    await focus(page);
    if (dragged) await dragInChat(page);
    await keyboard(page, kind, name, true);
    await heinzelComposer(page).pressSequentially("Hi");
    const typing = await place(page);
    assert.ok(typing.field <= ROOMS[name].height - ROOMS[name].keyboard, `${name} ${kind}: the field is in view`);
    check(`${name} ${kind} ${above} above${dragged ? ", dragged" : ""}`, await hide(page, kind, name), before);
  }
  for (const [from, to, kind, tick] of TURNED) {
    await stand(page, from);
    await focus(page);
    await keyboard(page, kind, from, true);
    await keyboard(page, kind, to, true);
    check(`${kind} turned to ${to}${tick ? "" : ", focus kept"}`, await hide(page, kind, to, tick), rest[to]);
  }
  await page.screenshot({ path: join(shots, `keyboard-place-${engine}.png`) });

  // Somebody who scrolled up to the page while the keyboard was open stays there.
  await stand(page, "phone upright");
  await focus(page);
  await keyboard(page, "app", "phone upright", true);
  await scrollTo(page, 0);
  await place(page);
  check("scrolled up meanwhile", (await hide(page, "app", "phone upright")).scroll, 0);

  // And somebody who scrolls while it goes, through both of its steps, is not thrown back.
  await stand(page, "phone upright");
  await focus(page);
  await keyboard(page, "app", "phone upright", true);
  await heinzelComposer(page).evaluate((field) => field.blur());
  const dragged = drag(page);
  const { width, height, late } = ROOMS["phone upright"];
  const frames = (count) =>
    page.evaluate(async (count) => {
      for (let n = 0; n < count; n += 1) await new Promise(requestAnimationFrame);
    }, count);
  await frames(5);
  await page.setViewportSize({ width, height: height - late });
  await frames(10);
  await page.setViewportSize({ width, height });
  await frames(10);
  await page.evaluate(() => {
    window.testLifted = true;
  });
  const { back, left } = await dragged;
  assert.ok(left > 0, "the page was still on its way when the keyboard was gone");
  check("scrolling while the keyboard goes", back <= 1 ? 0 : back, 0);
  assert.deepEqual(wrong, []);
} finally {
  await browser.close();
}
console.log(JSON.stringify({ engine, typed: TYPED.length, turned: TURNED.length }));
