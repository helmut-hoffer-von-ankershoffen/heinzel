// After typing the page stands exactly where it stood before the keyboard came: on a phone and a tablet, upright and in
// landscape, at the chat or a little above it, and at the chat too when the device was turned meanwhile. Two kinds of
// keyboard: Safari's shrinks only the visual viewport; the app's shrinks the page itself and goes in two steps. A phone's
// tick takes the focus from the field, a tablet's key to hide the keyboard leaves it there.
// Usage: node e2e/keyboard-place.mjs URL SCREENSHOT_DIR chromium|webkit
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed } from "./chat-ready.mjs";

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

const browser = await (engine === "webkit" ? webkit : chromium).launch();
const result = { engine, back: 0, turned: 0, own: 0 };

/** Where the page stands: the window, the scrolled workspace, the panel and the message field. */
const place = (page) =>
  page.evaluate(() => {
    const box = (selector) => document.querySelector(selector).getBoundingClientRect();
    const round = (value) => Math.round(value);
    return {
      window: round(scrollY),
      scroll: round(document.querySelector(".workspace-scroll").scrollTop),
      panel: round(box(".workspace-panel").top),
      field: round(box(".chat-panel-composer textarea").bottom),
      footer: round(box(".workspace-footer").top),
    };
  });

/** Let the page lay out, scroll and settle; the bars that went while writing linger for half a second. */
const settled = (page) => page.waitForTimeout(700);

async function open(name) {
  const { width, height } = ROOMS[name];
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
  await settled(page);
  return page;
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
    await page.waitForTimeout(150);
    await page.setViewportSize({ width, height });
  }
  await settled(page);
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
  await keyboard(page, kind, name, false);
}
const scrollTo = (page, top) =>
  page.evaluate((top) => {
    const box = document.querySelector(".workspace-scroll");
    box.scrollTop = top < 0 ? box.scrollTop + top : top;
  }, top);

const wrong = [];
const check = (name, now, before) => {
  if (JSON.stringify(now) !== JSON.stringify(before)) wrong.push({ name, now, before });
};

try {
  const rest = {};
  for (const name of Object.keys(ROOMS)) {
    const page = await open(name);
    rest[name] = await place(page);
    assert.ok(rest[name].scroll > 0, `${name}: the chat below the page is in view ${JSON.stringify(rest[name])}`);
    assert.ok(rest[name].field <= rest[name].footer, `${name}: and its field ${JSON.stringify(rest[name])}`);
    for (const kind of ["app", "safari"])
      for (const above of [0, 24]) {
        await scrollTo(page, 100_000);
        if (above) await scrollTo(page, -above);
        await settled(page);
        const before = await place(page);
        await focus(page);
        await keyboard(page, kind, name, true);
        await heinzelComposer(page).pressSequentially("Hi");
        const typing = await place(page);
        assert.ok(typing.field <= ROOMS[name].height - ROOMS[name].keyboard, `${name} ${kind}: the field is in view`);
        await hide(page, kind, name);
        const after = await place(page);
        if (!above) await page.screenshot({ path: join(shots, `keyboard-place-${engine}-${name}-${kind}.png`) });
        check(`${name} ${kind} ${above} above`, after, before);
        result.back += 1;
      }
    // Somebody who scrolled up to the page while the keyboard was open stays there.
    await scrollTo(page, 100_000);
    await settled(page);
    await focus(page);
    await keyboard(page, "app", name, true);
    await scrollTo(page, 0);
    await settled(page);
    await hide(page, "app", name);
    check(`${name} scrolled up meanwhile`, (await place(page)).scroll, 0);
    result.own += 1;
    await page.close();
  }
  for (const [from, to] of [
    ["phone upright", "phone landscape"],
    ["phone landscape", "phone upright"],
  ])
    for (const kind of ["app", "safari"])
      for (const tick of [true, false]) {
        const page = await open(from);
        await focus(page);
        await keyboard(page, kind, from, true);
        await keyboard(page, kind, to, true);
        await hide(page, kind, to, tick);
        check(`${kind} turned to ${to}${tick ? "" : ", focus kept"}`, await place(page), rest[to]);
        result.turned += 1;
        await page.close();
      }
  assert.deepEqual(wrong, []);
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
