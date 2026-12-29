// Pull to refresh with a finger (bead 6yhuf) on a mounted hz, as phone and as iPad: header and window stay, the sign
// comes out from under the header, and letting go past its point asks for each answer of the page once. A pull that is
// let go early, begins in a strip or a field, goes sideways or starts in the middle of the page asks for nothing.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";

const [, , link, engine] = process.argv;
const url = new URL(link);
const shots = process.env.HZ_SCREENSHOTS;
if (shots) mkdirSync(shots, { recursive: true });
const result = { errors: [], pulled: [] };
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const PAST = 170;

/**
 * One finger: by the browser's own input in Chromium. WebKit on a computer makes no touches (`Touch` can't be built), so
 * its page gets events that carry the same; the native rubber band is for the iOS Simulator to show.
 */
async function fingerOf(page) {
  if (engine === "chromium") {
    const session = await page.context().newCDPSession(page);
    const send = (type, touchPoints) => session.send("Input.dispatchTouchEvent", { type, touchPoints });
    return {
      down: (x, y) => send("touchStart", [{ x, y }]),
      move: (x, y) => send("touchMove", [{ x, y }]),
      up: () => send("touchEnd", []),
    };
  }
  const send = (type, x, y) =>
    page.evaluate(
      ([name, clientX, clientY]) => {
        if (name === "touchstart") globalThis.touched = document.elementFromPoint(clientX, clientY);
        const target = globalThis.touched;
        const touches = name === "touchend" ? [] : [{ identifier: 1, target, clientX, clientY }];
        const event = new Event(name, { bubbles: true, cancelable: true });
        target.dispatchEvent(Object.defineProperty(event, "touches", { value: touches }));
      },
      [type, x, y],
    );
  return {
    down: (x, y) => send("touchstart", x, y),
    move: (x, y) => send("touchmove", x, y),
    up: () => send("touchend", 0, 0),
  };
}

async function open(size, path) {
  const context = await browser.newContext({ ...size, hasTouch: true, serviceWorkers: "block", colorScheme: "dark" });
  const page = await context.newPage();
  page.on("pageerror", (error) => result.errors.push(error.message));
  /** The answers asked for since `asked` was last emptied; the heartbeats of the app are none of the page's. */
  const asked = [];
  page.on("request", (request) => {
    const { pathname, search } = new URL(request.url());
    if (request.headers()["x-heinzel-afresh"] && request.method() === "GET") asked.push(pathname + search);
  });
  const at = new URL(url);
  at.pathname = path;
  await openAppWithSetupClosed(page, at);
  const finger = await fingerOf(page);
  const pull = async (from, dy, { dx = 0, hold } = {}) => {
    await finger.down(...from);
    for (let i = 1; i <= 10; i += 1) await finger.move(from[0] + (dx * i) / 10, from[1] + (dy * i) / 10);
    await hold?.();
    await finger.up();
  };
  const sign = page.locator("[data-pull-sign]");
  const badge = sign.locator(".group");
  const top = () => page.locator(".workspace-topbar").evaluate((bar) => bar.getBoundingClientRect().top);
  const quiet = async (why) => {
    await page.waitForTimeout(500);
    assert.deepEqual(asked, [], why);
    assert.equal(await sign.getAttribute("data-pull-sign"), "rest", why);
  };
  const shot = (name) => shots && page.screenshot({ path: `${shots}/${engine}-${name}.png` });
  /** A pull past the point: the sign is ready while the finger is down, nothing else moves, and the round ends well. */
  const refresh = async (from, name) => {
    const bar = await top();
    await pull(from, PAST, {
      hold: async () => {
        await page.waitForFunction(() => document.querySelector("[data-pull-sign] .group[data-ready]"));
        const out = await badge.boundingBox();
        assert.ok(out.y >= bar + 48, `${name}: the sign stands under the header: ${out.y}`);
        assert.equal(await top(), bar, `${name}: the header stays`);
        assert.equal(await page.evaluate(() => window.scrollY), 0, `${name}: the window stays`);
        assert.deepEqual(asked, [], `${name}: nothing is asked before the finger lets go`);
        await shot(`${name}-pulled`);
        // The browser takes the finger's end before the page has heard of it, and the sign still says "new" from the
        // pull before: only what it says from here on is this round.
        await sign.evaluate((element) => {
          globalThis.stages = [];
          globalThis.stagesSeen?.disconnect();
          globalThis.stagesSeen = new MutationObserver(() => globalThis.stages.push(element.dataset.pullSign));
          globalThis.stagesSeen.observe(element, { attributeFilter: ["data-pull-sign"] });
        });
      },
    });
    await page.waitForFunction(() => globalThis.stages.length >= 2, null, { timeout: 15000 });
    assert.deepEqual(
      await page.evaluate(() => globalThis.stages),
      ["reading", "new"],
      `${name}: one round, to its end`,
    );
    assert.ok(asked.length > 0, `${name}: it reads`);
    assert.equal(new Set(asked).size, asked.length, `${name}: each answer once: ${asked}`);
    asked.length = 0;
  };
  return { page, pull, refresh, quiet, sign, shot, asked, close: () => context.close() };
}

const PHONE = { viewport: { width: 390, height: 844 }, ...(engine === "chromium" ? { isMobile: true } : {}) };
const IPAD = { viewport: { width: 820, height: 1180 }, ...(engine === "chromium" ? { isMobile: true } : {}) };

try {
  const short = await open(PHONE, "/plugins/pulldemo/short");
  const reads = (count) => short.page.getByText(`Read ${count} times`, { exact: true }).waitFor({ timeout: 15000 });
  await reads(1);
  const middle = async (id) => {
    const box = await short.page.locator(id).boundingBox();
    return [box.x + 60, box.y + box.height / 2];
  };
  const words = await middle("#reads");
  await short.pull(words, 80);
  await short.quiet("let go early");
  await short.pull(words, 30, { dx: 200 });
  await short.quiet("sideways");
  await short.pull(await middle("#strip"), PAST);
  await short.quiet("a strip");
  await short.pull(await middle('[aria-label="Note"]'), PAST);
  await short.quiet("a field");
  await short.refresh(words, "short");
  await reads(2);
  // The same without a gesture.
  await short.page.getByRole("button", { name: "More workspace actions" }).click();
  await short.page.getByRole("button", { name: "Refresh", exact: true }).click();
  await reads(3);
  await short.page.waitForFunction(() => document.querySelector('[data-pull-sign="new"]'));
  // What can't be read is said in one line, and what was there stays.
  await short.page.route("**/api/pulldemo/short", (route) => route.abort());
  await short.pull(words, PAST);
  await short.page.getByText(/^(Part of this|This) could not be read again\.$/).waitFor();
  await reads(3);
  await short.shot("short-unread");
  await short.close();
  const tablet = await open(IPAD, "/plugins/pulldemo/short");
  await tablet.page.getByText("Read 4 times", { exact: true }).waitFor({ timeout: 15000 });
  // In the empty room below a short page, where the finger stands on the page itself: one pull must not eat the next.
  await tablet.refresh([300, 700], "ipad-short");
  await tablet.refresh([300, 700], "ipad-short-again");
  await tablet.close();
  result.pulled.push("short");

  const long = await open(IPAD, "/plugins/pulldemo/long");
  await long.page.getByText("Read 1 times", { exact: true }).waitFor({ timeout: 15000 });
  const scrolled = (to) =>
    long.page.evaluate((y) => {
      const main = document.getElementById("content");
      const box = main.scrollHeight > main.clientHeight + 1 ? main : document.querySelector(".workspace-scroll");
      if (y !== null) box.scrollTop = y;
      return box.scrollTop;
    }, to);
  await scrolled(900);
  assert.equal(await scrolled(null), 900);
  await long.pull([300, 400], PAST);
  await long.quiet("in the middle of a page a finger scrolls");
  if (engine === "chromium") assert.ok((await scrolled(null)) < 900, "and it did");
  await scrolled(0);
  await long.refresh([300, 400], "ipad-long");
  await long.page.getByText("Read 2 times", { exact: true }).waitFor();
  await long.close();
  result.pulled.push("long");

  const today = await open(PHONE, "/");
  await today.page.getByRole("main").waitFor();
  await today.page.waitForTimeout(1500);
  await today.refresh([195, 300], "today");
  await today.close();
  result.pulled.push("today");
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
