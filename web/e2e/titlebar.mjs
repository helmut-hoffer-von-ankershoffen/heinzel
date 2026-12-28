// The desktop app's integrated title bar in real Chromium, with the Electron bridge stubbed as preload.cjs exposes it
// on macOS, and the same page in a plain browser, which must keep its layout. There too: a plugin page's title shows
// the page's name whole at every width, and the plugin's name whole or not at all.
// Usage: node e2e/titlebar.mjs URL SCREENSHOT_DIR
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { TITLEBAR_HEIGHT, trafficLightPosition, WINDOW_BUTTON } from "../../desktop/src/window-options.js";
import { toPage } from "./chat-ready.mjs";
import { contributePage } from "./contributed-panel.mjs";

const [url, shots] = process.argv.slice(2);
if (!url || !shots) throw new Error("Usage: node e2e/titlebar.mjs URL SCREENSHOT_DIR");
mkdirSync(shots, { recursive: true });

const ROW = '[data-titlebar], .workspace-topbar, [data-placement="beside"] > .workspace-tabs';
const ROW_HEADER = `${ROW}, [data-placement="beside"]:not(:has(> .workspace-tabs)) .chat-panel-header`;

async function open(browser, desktop) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  if (desktop)
    await page.addInitScript(() => {
      window.heinzelDesktop = Object.freeze({
        workspaceAudio: true,
        titlebar: Object.freeze({ height: 44, left: 80, right: 0 }),
        lifecycle: () => Promise.resolve(null),
        onFullscreen: (callback) => {
          window.__titlebarFullscreen = callback;
          return () => {
            window.__titlebarFullscreen = null;
          };
        },
      });
    });
  await page.goto(url);
  await page.getByRole("heading", { name: "Today" }).waitFor();
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
  return page;
}

/** Every row segment's box and every interactive element inside the row, with its computed app region. */
const measure = (page) =>
  page.evaluate(
    ([row, header]) => {
      const box = (element) => {
        const rect = element.getBoundingClientRect();
        return { x: rect.x, y: rect.y, width: rect.width, height: rect.height, right: rect.right, bottom: rect.bottom };
      };
      const segments = [...document.querySelectorAll(header)].map((element) => ({
        name: element.className.toString().split(" ")[0] || "row",
        region: getComputedStyle(element).getPropertyValue("-webkit-app-region"),
        ...box(element),
      }));
      const drags = [...document.querySelectorAll(header)].filter(
        (element) => getComputedStyle(element).getPropertyValue("-webkit-app-region") === "drag",
      );
      const controls = [...document.querySelectorAll(header)]
        .flatMap((element) => [...element.querySelectorAll("a, button, [role=tab], input")])
        .filter((element) => element.getClientRects().length > 0)
        .map((element) => ({
          label: element.getAttribute("aria-label") ?? element.textContent?.trim().slice(0, 30),
          region: getComputedStyle(element).getPropertyValue("-webkit-app-region"),
          // Electron applies app regions in document order: a later drag box over a control takes its click back.
          coveredByLaterDrag: drags.some((drag) => {
            if (drag.contains(element) || !(element.compareDocumentPosition(drag) & Node.DOCUMENT_POSITION_FOLLOWING))
              return false;
            const a = element.getBoundingClientRect();
            const b = drag.getBoundingClientRect();
            return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
          }),
          ...box(element),
        }));
      const badge = document.querySelector(row)?.querySelector("button .rounded-full");
      return {
        desktop: document.documentElement.hasAttribute("data-desktop-titlebar"),
        inset: getComputedStyle(document.documentElement).getPropertyValue("--titlebar-inset-left").trim(),
        topbar: box(document.querySelector(".workspace-topbar")),
        segments,
        controls,
        badge: badge ? box(badge) : null,
      };
    },
    [ROW, ROW_HEADER],
  );

/** Where Electron puts the traffic lights' centre, from the window's top: the line every toolbar icon must share. */
const LIGHTS = trafficLightPosition().y + WINDOW_BUTTON / 2;
const TOOLBAR = ["Collapse navigation", "Expand navigation", "Today", "Notifications", "Search"];

/** The vertical centre of each sidebar toolbar icon shown, by its button's name. */
const iconCentres = (page) =>
  page.evaluate((names) => {
    const centres = {};
    for (const name of names)
      for (const button of document.querySelectorAll(`button[aria-label="${name}"], a[aria-label="${name}"]`)) {
        const icon = button.querySelector("svg");
        const rect = icon?.getBoundingClientRect();
        if (rect && rect.height > 0 && rect.top < 44) centres[name] = rect.top + rect.height / 2;
      }
    return centres;
  }, TOOLBAR);

function assertLevel(centres, state, least = 4) {
  assert.equal(LIGHTS, TITLEBAR_HEIGHT / 2, "The lights sit on the row's centre line");
  assert.ok(
    Object.keys(centres).length >= least,
    `${state}: the toolbar icons are measured, got ${JSON.stringify(centres)}`,
  );
  for (const [name, centre] of Object.entries(centres))
    assert.ok(Math.abs(centre - LIGHTS) <= 0.5, `${state}: ${name} centre ${centre}, lights ${LIGHTS}`);
}

async function tabOrder(page, count) {
  await page.locator("body").focus();
  await page.evaluate(() => document.activeElement?.blur());
  const labels = [];
  const stops = [];
  for (let index = 0; index < count; index += 1) {
    await page.keyboard.press("Tab");
    // A page that has not taken keyboard focus yet can keep <body> on the first Tab: press until focus enters it.
    for (let tries = 0; index === 0 && tries < 3; tries += 1) {
      if (await page.evaluate(() => document.activeElement !== document.body)) break;
      await page.keyboard.press("Tab");
    }
    labels.push(await page.evaluate(() => document.activeElement?.getAttribute("aria-label") ?? ""));
    stops.push(
      await page.evaluate(() => document.activeElement?.outerHTML.replace(/ class="[^"]*"/g, "").slice(0, 120)),
    );
  }
  // What each stop was, for a failure message: an unlabelled stop otherwise reads as "".
  return Object.assign(labels, { stops });
}

/** Opens Notifications from the bell and checks the pane keeps clear of the row and every control in it is clickable. */
async function checkPane(page, bell, shot) {
  await page.getByRole("button", { name: "Notifications" }).nth(bell).click();
  const pane = page.locator("section[data-pane]");
  await pane.waitFor();
  const facts = await pane.evaluate((section) => {
    const drags = [...document.querySelectorAll("*")].filter(
      (element) => getComputedStyle(element).getPropertyValue("-webkit-app-region") === "drag",
    );
    const top = section.getBoundingClientRect().top;
    const controls = [...section.querySelectorAll("a, button, [role=tab], input")]
      .filter((element) => element.getClientRects().length > 0)
      .map((element) => {
        const rect = element.getBoundingClientRect();
        const [x, y] = [rect.x + rect.width / 2, rect.y + rect.height / 2];
        // A filter tab scrolled out of its row is not visible, so nothing can be on top of it.
        const clip = element.parentElement.getBoundingClientRect();
        const visible = x >= clip.left && x <= clip.right && y >= clip.top && y <= clip.bottom;
        // A disabled button takes no pointer events (it reads as its row), so only an enabled one must be hit.
        const centre = visible && !element.disabled ? document.elementFromPoint(x, y) : element;
        return {
          label: element.getAttribute("aria-label") ?? element.textContent?.trim().slice(0, 30),
          region: getComputedStyle(element).getPropertyValue("-webkit-app-region"),
          top: rect.top,
          onTop: centre === element || element.contains(centre),
          coveredByLaterDrag: drags.some((drag) => {
            if (drag.contains(element) || !(element.compareDocumentPosition(drag) & Node.DOCUMENT_POSITION_FOLLOWING))
              return false;
            const box = drag.getBoundingClientRect();
            return rect.left < box.right && box.left < rect.right && rect.top < box.bottom && box.top < rect.bottom;
          }),
        };
      });
    return { top, region: getComputedStyle(section).getPropertyValue("-webkit-app-region"), controls };
  });
  assert.ok(facts.top >= 44, `The Notifications pane starts under the title bar row (top ${facts.top})`);
  assert.equal(facts.region, "no-drag", "The pane claims its box from the drag region");
  assert.ok(facts.controls.some((control) => control.label === "Close notifications"));
  for (const control of facts.controls) {
    assert.ok(control.top >= 44, `${control.label} is outside the title bar row`);
    assert.equal(control.coveredByLaterDrag, false, `${control.label} is under no later drag box`);
    assert.ok(control.onTop, `${control.label} is on top at its centre`);
  }
  await page.screenshot({ path: join(shots, shot) });
  await page.getByRole("button", { name: "Close notifications" }).click();
  await pane.waitFor({ state: "detached" });
  return facts.top;
}

let browser;
try {
  browser = await chromium.launch();
} catch {
  browser = await chromium.launch({ channel: "chrome" });
}
/** What of "Plugin: Page" the bar shows at each width, as whole names; a name cut in two fails. */
async function titleNames(browser) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 700 } });
  await contributePage(page, "Heinzel Unforeseen: Latent Specimens");
  await page.goto(url);
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
  await page.evaluate(() => {
    history.pushState(null, "", "/plugins/specimen");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  const title = page.getByRole("button", { name: "Heinzel Unforeseen: Latent Specimens" });
  const shown = {};
  const names = () =>
    title.evaluate((button) => {
      const row = button.firstElementChild;
      const line = row.getBoundingClientRect();
      return [...row.children].map((name) => {
        const box = name.getBoundingClientRect();
        const words = name.querySelector(".truncate") ?? name;
        return {
          text: name.textContent.trim(),
          left: box.left - line.left,
          shown: box.top < line.bottom - 1,
          whole: words.scrollWidth <= words.clientWidth + 1 && box.left >= line.left - 1 && box.right <= line.right + 1,
        };
      });
    });
  for (const width of [1440, 430, 390]) {
    await page.setViewportSize({ width, height: 700 });
    // The bar changes to its narrow form a moment after the window: what counts is what stays.
    await page.waitForTimeout(500);
    // On a phone's width the newcomer's chat, open beside the page until now, has the whole window.
    if (width < 1024) await toPage(page);
    await title.waitFor();
    const seen = (await names()).filter((name) => name.shown);
    for (const name of seen) assert.ok(name.whole, `${width} px: "${name.text}" is cut: ${JSON.stringify(seen)}`);
    assert.ok(Math.min(...seen.map((name) => name.left)) <= 1, `${width} px: the title starts at the left`);
    shown[width] = seen.map((name) => name.text);
    await page.screenshot({
      path: join(shots, `titlebar-names-${width}.png`),
      clip: { x: 0, y: 0, width, height: 60 },
    });
  }
  await page.close();
  return shown;
}

const result = {};
try {
  // A browser: no title bar mode, the 48 px top line as before.
  const web = await open(browser, false);
  const plain = await measure(web);
  assert.equal(plain.desktop, false);
  assert.equal(plain.topbar.height, 48, "The browser keeps its 48 px top line");
  assert.ok(
    plain.segments.every((segment) => segment.region !== "drag"),
    "Nothing drags a browser window",
  );
  await web.screenshot({ path: join(shots, "titlebar-browser.png") });
  // The browser's Notifications pane still starts at the top: the row's height is 0 there.
  await web.getByRole("button", { name: "Notifications" }).first().click();
  assert.equal(await web.locator("section[data-pane]").evaluate((pane) => pane.getBoundingClientRect().top), 0);
  await web.getByRole("button", { name: "Close notifications" }).click();
  result.browser = { topbar: plain.topbar.height };
  await web.close();
  result.names = await titleNames(browser);

  const page = await open(browser, true);
  const bar = await measure(page);
  assert.equal(bar.desktop, true);
  assert.equal(bar.inset, "80px");
  for (const segment of bar.segments) {
    assert.equal(segment.y, 0, `${segment.name} starts at the window's top`);
    assert.equal(segment.height, 44, `${segment.name} is the 44 px row`);
    assert.equal(segment.region, "drag", `${segment.name} drags the window`);
  }
  assert.ok(bar.controls.length >= 6, "The row holds the sidebar icons and the header's controls");
  for (const control of bar.controls) {
    assert.equal(control.region, "no-drag", `${control.label} is clickable, not a drag handle`);
    assert.equal(control.coveredByLaterDrag, false, `${control.label} is under no later drag box`);
    assert.ok(control.x >= 80, `${control.label} stays clear of the traffic lights`);
    assert.ok(control.bottom <= 44, `${control.label} fits the row`);
  }
  if (bar.badge) assert.ok(bar.badge.y >= 0 && bar.badge.bottom <= 44, "The bell's badge is fully visible");
  const level = await iconCentres(page);
  assertLevel(level, "open");
  const order = await tabOrder(page, 5);
  assert.deepEqual(
    order.slice(1, 5),
    ["Collapse navigation", "Today", "Notifications", "Search"],
    `tab stops: ${order.stops.join(" | ")}`,
  );
  await page.screenshot({ path: join(shots, "titlebar-desktop.png") });
  await page.screenshot({
    path: join(shots, "titlebar-desktop-top.png"),
    clip: { x: 0, y: 0, width: 1440, height: 96 },
  });
  result.desktop = { segments: bar.segments.length, controls: bar.controls.length, order };

  // A dialog over the row takes its box back from the drag region, so its top edge stays clickable.
  await page.getByRole("button", { name: "Search" }).click();
  const dialog = page.getByRole("dialog").first();
  await dialog.waitFor();
  assert.equal(
    await dialog.evaluate((element) => getComputedStyle(element).getPropertyValue("-webkit-app-region")),
    "no-drag",
  );
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "hidden" });

  // Full screen: the lights are gone and the toggle moves to the start; the row keeps its height.
  await page.evaluate(() => window.__titlebarFullscreen?.(true));
  await page.waitForFunction(
    () => getComputedStyle(document.documentElement).getPropertyValue("--titlebar-inset-left").trim() === "0px",
  );
  const full = await measure(page);
  assert.equal(full.inset, "0px");
  assert.ok(full.controls[0].x < 80, "The toggle moves to the start in full screen");
  assert.ok(full.segments.every((segment) => segment.height === 44));
  assertLevel(await iconCentres(page), "full screen");
  await page.evaluate(() => window.__titlebarFullscreen?.(false));
  await page.waitForFunction(
    () => getComputedStyle(document.documentElement).getPropertyValue("--titlebar-inset-left").trim() === "80px",
  );

  result.paneTop = await checkPane(page, 0, "titlebar-desktop-notifications.png");

  // Collapsed: the expand button sits after the lights and the main header starts after it.
  await page.getByRole("button", { name: "Collapse navigation" }).click();
  // Measure the settled rail, not its width transition.
  await page.waitForFunction(() => document.querySelector("aside[aria-label]")?.getBoundingClientRect().width === 56);
  const expand = await page.getByRole("button", { name: "Expand navigation" }).boundingBox();
  assert.ok(expand && expand.x >= 80 && expand.y + expand.height <= 44);
  const rail = await measure(page);
  assert.equal(
    await page.evaluate(
      ([x, y]) => document.elementFromPoint(x, y)?.closest("button")?.getAttribute("aria-label"),
      [expand.x + expand.width / 2, expand.y + expand.height / 2],
    ),
    "Expand navigation",
    "The expand button is on top where it overhangs the main column",
  );
  for (const control of rail.controls) {
    assert.equal(control.coveredByLaterDrag, false, `${control.label} is under no later drag box when collapsed`);
    assert.ok(control.x >= 80, `${control.label} stays clear of the traffic lights when collapsed`);
    if (control.label !== "Expand navigation")
      assert.ok(control.x >= expand.x + expand.width, `${control.label} starts after the expand button`);
  }
  const collapsedLevel = await iconCentres(page);
  // Collapsed, the row holds the expand button; the rail keeps the other icons below it.
  assertLevel(collapsedLevel, "collapsed", 1);
  assert.ok("Expand navigation" in collapsedLevel, "The expand button is measured when collapsed");
  await page.screenshot({ path: join(shots, "titlebar-desktop-collapsed.png") });
  await page.screenshot({
    path: join(shots, "titlebar-desktop-collapsed-top.png"),
    clip: { x: 0, y: 0, width: 1440, height: 96 },
  });
  result.collapsedPaneTop = await checkPane(page, 0, "titlebar-desktop-notifications-collapsed.png");
  result.collapsed = { expandX: expand.x };
  result.level = { lights: LIGHTS, open: Object.keys(level).length, collapsed: Object.keys(collapsedLevel).length };
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
