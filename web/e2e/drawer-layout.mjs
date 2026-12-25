// The phone navigation drawer's layout against a real isolated `hz ui` (tests/e2e/web_ui_test.py), never the live app.
// The drawer is exactly the viewport high, only its navigation list scrolls (to the last item), the account row stays
// pinned at the bottom, the page behind never scrolls, and the account menu opens above the row, inside the viewport,
// scrolling itself when it is taller than the room. Pulled to the left the drawer follows and closes, a short pull
// springs back, and an upward one still scrolls the list. Mobile emulation in WebKit or Chromium, not a physical iPhone.
// Usage: node e2e/drawer-layout.mjs URL SCREENSHOT_DIR [webkit|chromium]
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";

const [url, shots, engine = "webkit"] = process.argv.slice(2);
assert.ok(url && shots, "Usage: node e2e/drawer-layout.mjs URL SCREENSHOT_DIR [webkit|chromium]");
assert.equal(new URL(url).hostname, "127.0.0.1");
assert.ok(engine === "webkit" || engine === "chromium", `Unknown engine "${engine}"`);
mkdirSync(shots, { recursive: true });
const browser = await (engine === "webkit" ? webkit : chromium).launch();
// Enough bookmarks that the list is taller than any phone: the drawer must scroll it, not itself.
const bookmarks = Array.from({ length: 14 }, (_, index) => ({
  id: `b-${index + 1}`,
  kind: "bookmark",
  title: `Bookmark ${index + 1}`,
  url: `https://site${index + 1}.example/`,
  origin: `https://site${index + 1}.example`,
  parent: null,
  depth: 0,
}));
const LAST = `Bookmark ${bookmarks.length}`;
const result = { engine, cases: [] };

/** Every box the checks need, in viewport pixels; `scroll` records each element that could carry the page. */
const facts = (page) =>
  page.evaluate((lastTitle) => {
    const dialog = document.querySelector("dialog.mobile-navigation");
    const nav = dialog.querySelector("nav");
    const account = dialog.querySelector('[aria-haspopup="menu"]');
    const style = getComputedStyle(dialog);
    const box = (element) => {
      const { top, bottom, left, right } = element.getBoundingClientRect();
      return { top, bottom, left, right };
    };
    const menu = document.querySelector('[role="menu"]');
    return {
      viewport: { width: innerWidth, height: visualViewport?.height ?? innerHeight },
      dialog: { ...box(dialog), padBottom: Number.parseFloat(style.paddingBottom), overflow: style.overflowY },
      dialogScroll: { top: dialog.scrollTop, height: dialog.scrollHeight, client: dialog.clientHeight },
      nav: {
        ...box(nav),
        top_: nav.scrollTop,
        max: nav.scrollHeight - nav.clientHeight,
        overscroll: getComputedStyle(nav).overscrollBehaviorY,
      },
      // What stands first: the header's Home, or on a phone, whose bottom bar has Home, the Close beside the account.
      fixed: box(dialog.querySelector('a[href="/"], button[aria-label="Close"]')),
      account: box(account.parentElement),
      last: box(
        [...nav.querySelectorAll("a, button")].find((element) => element.textContent?.trim() === lastTitle) ?? nav,
      ),
      menu: menu && {
        ...box(menu),
        scrollHeight: menu.scrollHeight,
        clientHeight: menu.clientHeight,
        overflow: getComputedStyle(menu).overflowY,
      },
      scroll: {
        document: document.scrollingElement?.scrollTop ?? 0,
        workspace: document.querySelector(".workspace-scroll")?.scrollTop ?? 0,
        main: document.querySelector("main#content")?.scrollTop ?? 0,
        dialog: dialog.scrollTop,
      },
    };
  }, LAST);

/** A pull from one point to another, then `held` before it is let go: a finger in Chromium, in WebKit the mouse. */
async function pull(page, from, to, held = async () => {}) {
  const steps = 12;
  const at = (step) => ({ x: from.x + ((to.x - from.x) * step) / steps, y: from.y + ((to.y - from.y) * step) / steps });
  if (engine === "chromium") {
    const session = await page.context().newCDPSession(page);
    const touch = (type, touchPoints) => session.send("Input.dispatchTouchEvent", { type, touchPoints });
    await touch("touchStart", [at(0)]);
    for (let step = 1; step <= steps; step += 1) await touch("touchMove", [at(step)]);
    await held();
    await touch("touchEnd", []);
    await session.detach();
  } else {
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(to.x, to.y, { steps });
    await held();
    await page.mouse.up();
  }
}

const near = (actual, expected, label) =>
  assert.ok(Math.abs(actual - expected) <= 1, `${label}: ${actual} vs ${expected}`);

async function drive(viewport) {
  const context = await browser.newContext({
    viewport,
    isMobile: true,
    hasTouch: true,
    serviceWorkers: "block",
    proxy: { server: "http://127.0.0.1:9", bypass: "127.0.0.1,localhost" },
  });
  await context.route("**/*", (route) =>
    new URL(route.request().url()).origin === new URL(url).origin ? route.continue() : route.abort(),
  );
  await context.route(/\/api\/system\/bookmark\/(list|fetch-favicons)(\?|$)/, (route) =>
    route.fulfill({ json: { bookmarks, favicons: {}, restorable: [] } }),
  );
  await context.addInitScript(() => {
    window.heinzelDesktop = { mobileWorkspace: true };
  });
  const page = await context.newPage();
  const name = `${engine}-${viewport.width}x${viewport.height}`;
  try {
    await openAppWithSetupClosed(page, new URL(url));
    await page.getByRole("button", { name: "Open navigation", exact: true }).click();
    const drawer = page.locator("dialog.mobile-navigation");
    await drawer.waitFor();
    await drawer.getByText(LAST, { exact: true }).waitFor({ state: "attached" });
    // Expert mode lists every group, as the owner's phone did.
    await drawer.getByRole("link", { name: "Workflow", exact: true }).waitFor({ state: "attached" });
    const before = await facts(page);

    // The drawer is the viewport, top to bottom, and is no scroll container of its own.
    near(before.dialog.top, 0, "drawer top");
    near(before.dialog.bottom, before.viewport.height, "drawer bottom");
    assert.equal(before.dialog.overflow, "clip", "the drawer itself never scrolls");
    assert.ok(
      before.dialogScroll.height <= before.dialogScroll.client + 1,
      `drawer overflows: ${JSON.stringify(before.dialogScroll)}`,
    );
    assert.ok(before.nav.max > 0, "the list is taller than the drawer, so it scrolls");
    assert.equal(before.nav.overscroll, "contain", "a swipe past the list's end never carries on to the page");

    // Scroll the list to its last item the way each engine can: wheel gestures, or a focus-style scrollIntoView that
    // walks every scrollable ancestor (what iOS does on focus). Then also try to move the drawer itself.
    if (engine === "chromium") {
      const navBox = await drawer.locator("nav").boundingBox();
      await page.mouse.move(navBox.x + navBox.width / 2, navBox.y + navBox.height / 2);
      for (let step = 0; step < 12; step += 1) await page.mouse.wheel(0, 300);
      const accountBox = await drawer.locator('[aria-haspopup="menu"]').boundingBox();
      await page.mouse.move(accountBox.x + 4, accountBox.y + accountBox.height / 2);
      for (let step = 0; step < 4; step += 1) await page.mouse.wheel(0, 300);
      await page.mouse.move(viewport.width - 8, viewport.height / 2);
      for (let step = 0; step < 4; step += 1) await page.mouse.wheel(0, 300);
    } else {
      // Mobile WebKit takes no wheel: a focus-style scrollIntoView walks every scrollable ancestor, as iOS does on
      // focus, then the list is flung to its end.
      await drawer.getByText(LAST, { exact: true }).evaluate((element) => {
        element.scrollIntoView({ block: "end" });
        const nav = element.closest("nav");
        nav.scrollTop = nav.scrollHeight;
      });
    }
    await page.evaluate(() => {
      document.querySelector("dialog.mobile-navigation").scrollTop = 10_000;
    });
    await page.waitForFunction(() => {
      const nav = document.querySelector("dialog.mobile-navigation nav");
      return nav.scrollTop >= nav.scrollHeight - nav.clientHeight - 1;
    });
    const scrolled = await facts(page);
    near(scrolled.nav.top_, scrolled.nav.max, "the list scrolled to its end");
    assert.ok(
      scrolled.last.bottom <= scrolled.nav.bottom + 1 && scrolled.last.top >= scrolled.nav.top - 1,
      "last item visible in the list",
    );
    assert.deepEqual(
      scrolled.scroll,
      before.scroll,
      "nothing but the list scrolled: not the drawer, not the page behind",
    );
    // Header and account row stay where they were; the account row ends at the drawer's content edge: no empty band.
    near(scrolled.fixed.top, before.fixed.top, "header or Close pinned");
    near(scrolled.account.bottom, before.account.bottom, "account row pinned");
    near(scrolled.account.bottom, scrolled.dialog.bottom - scrolled.dialog.padBottom, "no band below the account row");
    assert.ok(scrolled.account.top >= scrolled.nav.bottom - 1, "the account row is below the list, never over it");
    await page.screenshot({ path: join(shots, `drawer-${name}-scrolled.png`) });

    // The account menu: above its row, wholly inside the viewport, scrolling itself when taller than the room.
    await drawer.locator('[aria-haspopup="menu"]').click();
    const menu = page.getByRole("menu");
    await menu.waitFor();
    await page.waitForFunction(() => document.querySelector('[role="menu"]')?.style.visibility !== "hidden");
    const opened = await facts(page);
    assert.ok(
      opened.menu.top >= -1 && opened.menu.bottom <= opened.viewport.height + 1,
      `menu off screen: ${JSON.stringify(opened.menu)}`,
    );
    assert.ok(opened.menu.left >= -1 && opened.menu.right <= opened.viewport.width + 1, "menu inside the width");
    assert.ok(opened.menu.bottom <= opened.account.top + 1, "the menu opens above the account row");
    const scrolls = opened.menu.scrollHeight > opened.menu.clientHeight + 1;
    if (scrolls) assert.equal(opened.menu.overflow, "auto", "a menu taller than the room scrolls");
    await menu
      .getByText(/Learn more/)
      .first()
      .scrollIntoViewIfNeeded();
    const atEnd = await facts(page);
    assert.deepEqual(atEnd.scroll, before.scroll, "scrolling the menu leaves the page behind");
    const learn = await menu
      .getByText(/Learn more/)
      .first()
      .boundingBox();
    assert.ok(
      learn && learn.y >= opened.menu.top - 1 && learn.y + learn.height <= opened.menu.bottom + 1,
      "last menu item reachable",
    );
    await page.screenshot({ path: join(shots, `drawer-${name}-menu.png`) });

    // By hand: up it scrolls the list, a little to the left it springs back, further it follows and closes.
    await page.keyboard.press("Escape");
    await menu.waitFor({ state: "hidden" });
    const list = await drawer.locator("nav").boundingBox();
    const middle = { x: list.x + list.width * 0.8, y: list.y + list.height / 2 };
    const isOpen = () => drawer.evaluate((element) => element.open);
    const place = () => drawer.evaluate((element) => element.getBoundingClientRect().left);
    // Chromium hands a finger's last move over with its next frame.
    const follows = (left) =>
      page.waitForFunction(
        (wanted) =>
          Math.abs(document.querySelector("dialog.mobile-navigation").getBoundingClientRect().left - wanted) <= 1,
        left,
        { timeout: 5000 },
      );
    if (engine === "chromium") {
      await drawer.locator("nav").evaluate((element) => {
        element.scrollTop = 0;
      });
      await pull(page, middle, { x: middle.x - 8, y: list.y + 10 });
      await page.waitForFunction(() => document.querySelector("dialog.mobile-navigation nav").scrollTop > 20);
      near(await place(), 0, "scrolling the list leaves the drawer in its place");
    }
    await pull(page, middle, { x: middle.x - 40, y: middle.y }, async () => {
      await follows(-40);
      await page.waitForTimeout(150); // it rests: no flick
    });
    await page.waitForFunction(() => {
      const { style } = document.querySelector("dialog.mobile-navigation");
      return style.transform === "" && style.transition === "";
    });
    near(await place(), 0, "a short pull springs back");
    assert.equal(await isOpen(), true, "a short pull closes nothing");
    const address = page.url();
    await pull(page, middle, { x: middle.x - 180, y: middle.y + 6 }, async () => {
      await follows(-180);
      await page.screenshot({ path: join(shots, `drawer-${name}-pulled.png`) });
    });
    await page.waitForFunction(() => !document.querySelector("dialog.mobile-navigation").open);
    assert.equal(page.url(), address, "a pull presses nothing it began on");
    await page.getByRole("button", { name: "Open navigation", exact: true }).click();
    near(await place(), 0, "opened again it stands in its place");
    result.cases.push({
      viewport,
      listScrolls: true,
      pinned: true,
      menuInside: true,
      menuScrolls: scrolls,
      pulled: true,
      pageStill: true,
    });
  } finally {
    await context.close();
  }
}

try {
  // Two phones from the report, and a short one where the menu must scroll inside the room above the row.
  for (const viewport of [
    { width: 375, height: 812 },
    { width: 390, height: 844 },
    { width: 375, height: 420 },
  ])
    await drive(viewport);
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
