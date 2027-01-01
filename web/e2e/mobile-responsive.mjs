// Focused mobile/touch viewport proof for the app served by `hz ui` (tests/e2e/web_ui_test.py).
// These are Chromium/WebKit emulations, not physical iPhone Safari.
// Usage: node e2e/mobile-responsive.mjs URL SCREENSHOT_DIR [SECTION]. SECTION is one viewport name or "phone" (the
// scroll, sound and notification flows), "updates-actions", "share-chromium" / "share-webkit", or
// "native-audio-chromium" / "native-audio-webkit" (which need a server with the feature on and the album picked).
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import ts from "typescript";
import { backToPage, openDetails, toChat, toPage } from "./chat-ready.mjs";
import { contributePanel } from "./contributed-panel.mjs";
import { installCrew, showCrew } from "./crew-mobile.mjs";
import { dismissFooterPanes } from "./dismiss-panes.mjs";
import { fetchOnce, ONE_CONNECTION } from "./fetch-once.mjs";
import { openFooterPane } from "./footer-pane.mjs";
import { reportMediaFailure, watchMedia } from "./media-diagnostics.mjs";
import { exerciseNativeAudio } from "./native-audio.mjs";
import { closeNavigation, hasDrawer, openNavigation, openTerminal, pressHeaderAction } from "./open-navigation.mjs";
import { contributeGallery, exercisePluginGallery } from "./plugin-gallery.mjs";
import { scrollSettled } from "./settle.mjs";

// Fixed, credential-free checkpoints for timeout diagnosis; do not interpolate page or URL data.
function stage(name) {
  console.error(`MOBILE_STAGE:${name}`);
  console.error(`MOBILE_ELAPSED:${Math.round(performance.now() / 1000)}`);
}
stage("launch");
const [url, shots] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
const section = process.argv[4] ?? "all";
const nativeAudio = section === "native-audio-chromium" || section === "native-audio-webkit";
const useWebKit =
  section === "share-webkit" ||
  section === "native-audio-webkit" ||
  (section !== "share-chromium" && !nativeAudio && process.env.PLAYWRIGHT_BROWSER === "webkit");
const browser = useWebKit
  ? await webkit.launch()
  : await chromium.launch().catch(() => chromium.launch({ channel: "chrome" }));
stage("launched");
const cases = [
  { name: "narrow-portrait", width: 360, height: 780 },
  { name: "wide-portrait", width: 430, height: 932 },
  { name: "short-portrait", width: 390, height: 667 },
  { name: "narrow-landscape", width: 844, height: 390 },
  { name: "wide-landscape", width: 932, height: 430 },
  { name: "short-landscape", width: 844, height: 320 },
];
const phones = [...cases];
assert.ok(
  section === "all" ||
    section === "phone" ||
    nativeAudio ||
    ["updates-actions", "share-chromium", "share-webkit", "native-layout"].includes(section) ||
    cases.some((spec) => spec.name === section),
  `Unknown mobile section "${section}"`,
);
// A viewport section keeps just its own case; "phone" keeps none, and runs the phone flows instead.
if (section !== "all") cases.splice(0, cases.length, ...cases.filter((spec) => spec.name === section));
const runPhone = section === "all" || section === "phone";
// Discover route literals from the real router so new screens join the mobile sweep automatically.
const routeSource = ts.createSourceFile(
  "App.tsx",
  readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8"),
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
const routePaths = new Set(["/"]);
function discoverRoutes(node) {
  if (
    ts.isPropertyAssignment(node) &&
    node.name.getText(routeSource) === "path" &&
    ts.isStringLiteral(node.initializer)
  ) {
    const path = node.initializer.text;
    if (!path.includes(":") && path !== "*" && path !== "settings" && path !== "notifications")
      routePaths.add(`/${path}`);
  }
  ts.forEachChild(node, discoverRoutes);
}
discoverRoutes(routeSource);
const result = {
  engine: `${useWebKit ? "WebKit" : "Chromium"} ${browser.version()}`,
  evidence: "mobile/touch emulation; not physical iPhone Safari",
  cases: [],
};

/**
 * A phone's bottom bar: the menu, Today, Notifications and Search stay one tap away at the thumb, every target is whole
 * and at least 44 px high, and none covers the next.
 */
async function assertQuickNavigation(page, name) {
  const bar = page.getByRole("navigation", { name: "Quick navigation" });
  for (const target of [
    bar.getByRole("button", { name: /^Open navigation/ }),
    bar.getByRole("link", { name: "Today", exact: true }),
    bar.getByRole("button", { name: /^Notifications(,|$)/ }),
    bar.getByRole("button", { name: "Search", exact: true }),
  ])
    await assertTouchTarget(target, "quick navigation", name);
  const boxes = await bar
    .locator("a:visible, button:visible")
    .evaluateAll((targets) => targets.map((target) => target.getBoundingClientRect().toJSON()));
  for (const [index, box] of boxes.entries()) {
    assert.ok(box.bottom <= page.viewportSize().height + 0.5, `${name}: the bar is on screen`);
    if (index) assert.ok(box.left >= boxes[index - 1].right - 0.5, `${name}: targets overlap in the bottom bar`);
  }
}

async function viewportFacts(page, name) {
  // The chat renders after the page: measure its scroll owner only once the conversation is there.
  await page.locator('[aria-label="Chat"] .overflow-y-auto').first().waitFor({ state: "attached", timeout: 10_000 });
  const facts = await page.evaluate(() => {
    const root = document.documentElement;
    const shell = document.querySelector('[data-testid="app-shell"]');
    const safe = document.createElement("div");
    safe.style.cssText = "position:fixed;padding-bottom:env(safe-area-inset-bottom);height:100dvh;visibility:hidden";
    document.body.append(safe);
    const safeAreaBottom = getComputedStyle(safe).paddingBottom;
    const dynamicHeight = safe.getBoundingClientRect().height;
    safe.remove();
    const main = document.querySelector("main");
    const conversation = document.querySelector('[aria-label="Chat"] .overflow-y-auto');
    return {
      width: innerWidth,
      height: innerHeight,
      documentWidth: root.scrollWidth,
      bodyWidth: document.body.scrollWidth,
      shell: shell?.getBoundingClientRect().toJSON(),
      shellClientHeight: shell?.clientHeight,
      safeAreaEnvSupported: CSS.supports("padding-bottom: env(safe-area-inset-bottom)"),
      safeAreaBottom,
      dynamicViewportUnitSupported: CSS.supports("height: 100dvh"),
      dynamicViewportHeight: dynamicHeight,
      visualViewport: window.visualViewport
        ? {
            width: window.visualViewport.width,
            height: window.visualViewport.height,
            scale: window.visualViewport.scale,
          }
        : null,
      scrollOwners: {
        main: main ? getComputedStyle(main).overflowY : null,
        workspace: getComputedStyle(document.querySelector(".workspace-scroll")).overflowY,
        conversation: conversation ? getComputedStyle(conversation).overflowY : null,
      },
    };
  });
  assert.ok(
    facts.documentWidth <= facts.width + 1,
    `${name}: document has horizontal overflow ${facts.documentWidth} > ${facts.width}`,
  );
  assert.ok(
    facts.bodyWidth <= facts.width + 1,
    `${name}: body has horizontal overflow ${facts.bodyWidth} > ${facts.width}`,
  );
  assert.ok(facts.dynamicViewportUnitSupported, `${name}: Chromium does not support dvh`);
  assert.ok(
    Math.abs(facts.dynamicViewportHeight - facts.height) <= 1,
    `${name}: 100dvh does not match viewport height`,
  );
  assert.ok(
    facts.scrollOwners.main === "auto" || facts.scrollOwners.workspace === "auto",
    `${name}: main content must be in a vertical scroll area`,
  );
  assert.equal(facts.scrollOwners.conversation, "auto", `${name}: chat conversation must own vertical scrolling`);
  return facts;
}

async function assertTouchTarget(locator, description, name) {
  const box = await locator.boundingBox();
  assert.ok(
    box && box.width >= 24 && box.height >= 24,
    `${name}: ${description} is too small for touch: ${JSON.stringify(box)}`,
  );
  return box;
}

async function assertContained(page, locator, name) {
  await locator.waitFor();
  // WebKit can keep reporting an animated ancestor as unstable even when the target is already
  // on screen. Scroll natively, then require a settled, visible box in the actual visual viewport.
  await locator.evaluate((element) =>
    element.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" }),
  );
  // Keep the previous box in the page so each animation-frame poll can stay synchronous.
  const sample = await locator.evaluateHandle((element) => ({ element, previous: null }));
  try {
    const settled = await page.waitForFunction(
      (sample) => {
        const { element, previous } = sample;
        const box = element.getBoundingClientRect(),
          viewport = visualViewport;
        sample.previous = box;
        return (
          previous !== null &&
          element.isConnected &&
          box.width > 0 &&
          box.height > 0 &&
          ["left", "top", "right", "bottom"].every((key) => Math.abs(previous[key] - box[key]) < 0.5) &&
          box.left >= (viewport?.offsetLeft ?? 0) - 1 &&
          box.top >= (viewport?.offsetTop ?? 0) - 1 &&
          box.right <= (viewport?.offsetLeft ?? 0) + (viewport?.width ?? innerWidth) + 1 &&
          box.bottom <= (viewport?.offsetTop ?? 0) + (viewport?.height ?? innerHeight) + 1
        );
      },
      sample,
      { polling: "raf", timeout: 5000 },
    );
    await settled.dispose();
  } catch (error) {
    // The bare timeout says neither where the element was nor what was visible.
    const last = await locator
      .evaluate((element) => {
        const { offsetLeft, offsetTop, width, height } = visualViewport;
        return { box: element.getBoundingClientRect(), viewport: { offsetLeft, offsetTop, width, height } };
      })
      .catch(() => "element gone");
    throw new Error(`${name}: not settled inside the visible viewport ${JSON.stringify(last)}`, { cause: error });
  } finally {
    await sample.dispose();
  }
  // DOM and visualViewport share layout coordinates; Playwright boundingBox can normalize pinch-pan offsets.
  const box = await locator.evaluate((element) => element.getBoundingClientRect().toJSON());
  const visible = await page.evaluate(() => ({
    left: visualViewport?.offsetLeft ?? 0,
    top: visualViewport?.offsetTop ?? 0,
    width: visualViewport?.width ?? innerWidth,
    height: visualViewport?.height ?? innerHeight,
  }));
  assert.ok(
    box &&
      box.x >= visible.left - 1 &&
      box.y >= visible.top - 1 &&
      box.x + box.width <= visible.left + visible.width + 1 &&
      box.y + box.height <= visible.top + visible.height + 1,
    `${name}: outside visible viewport ${JSON.stringify({ box, visible })}`,
  );
  return box;
}

/** The app's own scroll to a panel must end with all of it above the footer: the person has not scrolled yet. */
async function assertShownAtRest(page, locator, name) {
  const measure = (element) => {
    const { top, bottom } = element.getBoundingClientRect();
    const scroller = document.querySelector(".workspace-scroll").getBoundingClientRect();
    return { top, bottom, visibleTop: scroller.top, visibleBottom: scroller.bottom };
  };
  const steady = { key: "", frames: 0 };
  const deadline = Date.now() + 5000;
  let box;
  do {
    box = await locator.evaluate(measure);
    const key = JSON.stringify(box);
    steady.frames = key === steady.key ? steady.frames + 1 : 0;
    steady.key = key;
    if (steady.frames >= 5 && box.top >= box.visibleTop - 1 && box.bottom <= box.visibleBottom + 1) return;
    await page.waitForTimeout(50);
  } while (Date.now() < deadline);
  assert.fail(`${name}: not all in view after the app scrolled to it ${JSON.stringify(box)}`);
}

/** Shrink only the visual viewport, as Safari's on-screen keyboard does. */
async function installVisualKeyboard(page) {
  await page.evaluate(() => {
    window.__openVisualKeyboard = () => {
      window.originalVisualViewport = Object.getOwnPropertyDescriptor(window, "visualViewport");
      const viewport = Object.assign(new EventTarget(), {
        width: innerWidth,
        height: Math.max(240, innerHeight - 250),
        offsetLeft: 0,
        offsetTop: 0,
        scale: 1,
      });
      Object.defineProperty(window, "visualViewport", { configurable: true, value: viewport });
      window.dispatchEvent(new Event("resize"));
    };
  });
}

async function openVisualKeyboard(page) {
  await installVisualKeyboard(page);
  await page.evaluate(() => window.__openVisualKeyboard());
}

async function closeVisualKeyboard(page) {
  await page.evaluate(() => {
    Object.defineProperty(window, "visualViewport", window.originalVisualViewport);
    visualViewport.dispatchEvent(new Event("resize"));
  });
}

/** The keyboard must not cover the newest message, nor move someone who is reading further up. */
async function assertChatKeepsPlace(page, name) {
  const list = page.locator('[aria-label="Chat"] .overflow-y-auto:has(> [data-newest])');
  const place = async () => {
    await page.waitForTimeout(150); // several frames: a scroll event and the list's resize observer
    return list.evaluate((element) => ({
      top: element.scrollTop,
      height: element.clientHeight,
      hidden:
        element.querySelector("[data-newest]").getBoundingClientRect().bottom - element.getBoundingClientRect().bottom,
    }));
  };
  // One frame can bring both the keyboard's going and a scroll to the newest message: the list stays where that put it.
  await place(); // the keyboard before this one has gone: the list is at its end, and knows it
  await openVisualKeyboard(page);
  await place();
  await list.evaluate((element) => {
    Object.defineProperty(window, "visualViewport", window.originalVisualViewport);
    visualViewport.dispatchEvent(new Event("resize"));
    // The fixture's conversation is short: stand-in height above the newest message makes the real list scroll.
    const earlier = document.createElement("div");
    earlier.id = "mobile-earlier-messages";
    earlier.style.height = "2000px";
    element.prepend(earlier);
    const newest = element.querySelector("[data-newest]").getBoundingClientRect().bottom;
    element.scrollTop += newest - element.getBoundingClientRect().bottom;
  });
  const { top, height, hidden } = await place();
  const atOnce = JSON.stringify({ top, height, hidden });
  assert.ok(top > 0 && hidden <= 1, `${name}: the keyboard's going takes back a scroll ${atOnce}`);
  for (const where of ["newest", "further up"]) {
    await list.evaluate((element, up) => {
      const newest = element.querySelector("[data-newest]").getBoundingClientRect().bottom;
      element.scrollTop += newest - element.getBoundingClientRect().bottom + (up ? -900 : 0);
    }, where !== "newest");
    const before = await place();
    await openVisualKeyboard(page);
    const open = await place();
    await closeVisualKeyboard(page);
    const closed = await place();
    const facts = JSON.stringify({ before, open, closed });
    assert.ok(before.top > 0, `${name}: the conversation must scroll ${facts}`);
    if (name.endsWith("portrait")) assert.ok(open.height < before.height, `${name}: the list must shrink ${facts}`);
    if (where === "newest") {
      assert.ok(open.hidden <= 1, `${name}: the keyboard hides the newest message ${facts}`);
      assert.ok(closed.hidden <= 1, `${name}: closing the keyboard hides the newest message ${facts}`);
    } else {
      assert.ok(Math.abs(open.top - before.top) <= 1, `${name}: the keyboard moves a reader ${facts}`);
      assert.ok(Math.abs(closed.top - before.top) <= 1, `${name}: closing the keyboard moves a reader ${facts}`);
    }
  }
  await page.evaluate(() => document.getElementById("mobile-earlier-messages")?.remove());
}

/**
 * Wait until the phone workspace's scroll position, its scroll height and the panel below the page are unchanged for
 * three consecutive animation frames: a smooth scroll, the panel follower and content still loading all move them.
 */
async function settledScroll(page) {
  await page.evaluate(() => {
    window.__mobileScrollKey = undefined;
    window.__mobileScrollSteady = 0;
  });
  const handle = await page.waitForFunction(
    () => {
      const scroller = document.querySelector(".workspace-scroll");
      const panel = document.querySelector('[data-placement="below"]');
      if (!scroller || !panel) return false;
      const key = [
        scroller.scrollTop,
        scroller.scrollHeight,
        scroller.clientHeight,
        panel.getBoundingClientRect().bottom,
      ]
        .map((value) => Math.round(value))
        .join(":");
      window.__mobileScrollSteady = key === window.__mobileScrollKey ? window.__mobileScrollSteady + 1 : 0;
      window.__mobileScrollKey = key;
      return window.__mobileScrollSteady >= 3 && key;
    },
    null,
    { polling: "raf", timeout: 10_000 },
  );
  return handle.jsonValue();
}

async function showPage(page) {
  // Touch viewports can retain a hover target after a layout change. Move the mouse clear of the footer before
  // observing its panes; then wait for the safe-area/layout update to settle before sending a real touch tap.
  await page.mouse.move(3, 3);
  await dismissFooterPanes(page);
  // The chat of a phone stands alone: its own way back brings the page and the tabs.
  if (await backToPage(page).isVisible()) await backToPage(page).tap();
  const tab = page.getByRole("tab", { name: "Page", exact: true });
  if (!(await tab.isVisible())) return;
  await page.evaluate(() => {
    window.__mobilePageTabRect = undefined;
  });
  await page.waitForFunction(() => {
    const tabs = [...document.querySelectorAll('[role="tab"]')];
    const pageTab = tabs.find(
      (element) => element.getAttribute("aria-label") === "Page" || element.textContent?.trim() === "Page",
    );
    const footer = document.querySelector("footer");
    const panes = [...document.querySelectorAll("footer [aria-controls]")]
      .map((trigger) => document.getElementById(trigger.getAttribute("aria-controls") ?? ""))
      .filter((pane) => pane && pane.getClientRects().length > 0);
    if (!pageTab || !footer || footer.matches(":hover") || panes.length > 0) return false;
    const rect = pageTab.getBoundingClientRect();
    const current = `${rect.x}:${rect.y}:${rect.width}:${rect.height}`;
    const previous = window.__mobilePageTabRect;
    window.__mobilePageTabRect = current;
    return previous === current;
  });
  await tab.tap();
}

/**
 * The answer of `hz system update --preview` as the stream sends it: hz at `latest`, and one plugin that follows a
 * branch, so the pane always has something its button can do.
 */
function updatePreview(latest) {
  const plan = {
    current: "0.7.30",
    latest,
    core: "",
    desktop: false,
    desktop_running: false,
    daemon: false,
    token: `plan-${latest}`,
    plugins: [{ distribution: "heinzel-fixture", installed: "1.0.0", target: null, action: "refresh", detail: "" }],
  };
  const data = {
    before: "0.7.30",
    after: "0.7.30",
    latest,
    updated: false,
    previewed: true,
    message: "This was a preview; nothing was changed.",
    next: [],
    pinned_to: null,
    plugins: [],
    plan,
  };
  return `event: result\ndata: ${JSON.stringify({ data })}\n\n`;
}

/**
 * The footer has stood the same for a second. While a page loads, its items come one by one, and one that stood in the
 * bar moves to More: its open pane closes with that, so a tap before then opens a pane that is gone when it is measured.
 */
async function footerRests(page) {
  await page.waitForFunction(() => {
    const parts = [...document.querySelectorAll("[data-footer-part]")];
    const stands = parts.map((part) => `${part.dataset.footerPart}:${part.dataset.footerHidden ?? "bar"}`).join(" ");
    if (stands !== window.__footerStands) {
      window.__footerStands = stands;
      window.__footerSince = performance.now();
    }
    return stands !== "" && !stands.includes(":measuring") && performance.now() - window.__footerSince >= 1000;
  });
}

async function footerPane(page, id, label, ready) {
  if (ready) {
    await ready;
    await footerRests(page);
  }
  const pane = await openFooterPane(page, id, label, "tap");
  await assertOneActionRow(pane, `${id} pane`);
  return pane.locator("..");
}

/**
 * A pane's actions (design/README.md, "Actions"): one line of actions, the first with its words (or, when the row has
 * no room for them, the row's declared `data-words="none"`: the lead a named icon too), the rest named icons except a
 * link that leaves hz (`data-keeps-words`), and every target at least 44px on this touch screen.
 */
async function assertOneActionRow(pane, name) {
  const facts = await pane.evaluate((element) => {
    const row = element.querySelector("[data-pane-actions]");
    const actions = row ? [...row.querySelectorAll("[data-pane-action]")] : [];
    return {
      pointer: {
        coarse: matchMedia("(pointer: coarse)").matches,
        anyCoarse: matchMedia("(any-pointer: coarse)").matches,
        touchPoints: navigator.maxTouchPoints,
      },
      words: row?.getAttribute("data-words") ?? null,
      actions: actions.map((action) => {
        const box = action.getBoundingClientRect();
        return {
          top: Math.round(box.top),
          width: box.width,
          height: box.height,
          kind: action.getAttribute("data-pane-action"),
          text: action.textContent.trim(),
          label: action.getAttribute("aria-label"),
          keeps: action.hasAttribute("data-keeps-words"),
        };
      }),
    };
  });
  if (!facts.actions.length) return;
  const [lead, ...rest] = facts.actions;
  assert.equal(new Set(facts.actions.map((action) => action.top)).size, 1, `${name}: its actions wrap`);
  if (facts.words === "lead") assert.ok(lead.kind === "text" && lead.text, `${name}: the lead shows its words`);
  else if (facts.words === "none") assert.ok(lead.kind === "icon" && lead.label, `${name}: the lead's fallback icon`);
  if (facts.words !== "all")
    for (const action of rest)
      if (action.keeps) assert.ok(action.kind === "text" && action.text, `${name}: ${action.label} keeps its words`);
      else assert.ok(action.kind === "icon" && action.label, `${name}: ${action.text} is a named icon`);
  for (const action of facts.actions)
    assert.ok(
      action.height >= 44 && action.width >= 44,
      `${name}: ${action.label ?? action.text} is ${action.width}×${action.height}px, under 44px (${JSON.stringify(facts.pointer)})`,
    );
}

async function updateActionTargets() {
  const profiles = [
    { name: "desktop-fine", width: 1280, height: 800, touch: false, compact: false },
    { name: "portrait-fine", width: 390, height: 667, touch: false, compact: true },
    { name: "landscape-fine", width: 932, height: 430, touch: false, compact: true },
    { name: "desktop-coarse", width: 1280, height: 800, touch: true, compact: true },
  ];
  const measurements = [];
  for (const { name, width, height, touch, compact } of profiles) {
    const page = await browser.newPage({ viewport: { width, height }, hasTouch: touch, serviceWorkers: "block" });
    try {
      await page.route("**/api/update-status", (route) =>
        route.fulfill({ json: { current: "0.7.30", available: false, supported: true, check_failed: true } }),
      );
      await page.route("**/api/auto-update", (route) => route.fulfill({ json: { enabled: false, phase: "off" } }));
      // The pane names what its button installs from the plan it reads when it opens; nothing is installed here.
      await page.route(
        (address) => address.pathname === "/api/stream/system/update",
        (route) =>
          new URL(route.request().url()).searchParams.get("preview") === "true"
            ? route.fulfill({ contentType: "text/event-stream", body: updatePreview("0.7.30") })
            : route.abort(),
      );
      await page.goto(url);
      await page.locator("#splash").waitFor({ state: "hidden" });
      const pane = await openFooterPane(
        page,
        "@updates",
        "Couldn't check for updates right now",
        touch ? "tap" : "click",
      );
      const row = pane.locator("[data-pane-actions]");
      const manual = row.getByRole("button", { name: "Update anyway…", exact: true });
      const retry = row.getByRole("button", { name: "Check for updates", exact: true });
      await manual.waitFor();
      await retry.waitFor();
      if (compact) await row.evaluate((element) => element.style.setProperty("--spacing", "3px"));
      const facts = await row.evaluate((element) => ({
        width: innerWidth,
        height: innerHeight,
        fine: matchMedia("(pointer: fine)").matches,
        coarse: matchMedia("(pointer: coarse)").matches,
        anyCoarse: matchMedia("(any-pointer: coarse)").matches,
        touchPoints: navigator.maxTouchPoints,
        spacing: getComputedStyle(element).getPropertyValue("--spacing").trim(),
        targets: [...element.querySelectorAll("button[data-pane-action]")].map((button) => {
          const { left, right, top, bottom, width, height } = button.getBoundingClientRect();
          const middleX = (left + right) / 2;
          const middleY = (top + bottom) / 2;
          const edges = [
            [left + 2, middleY],
            [right - 2, middleY],
            [middleX, top + 2],
            [middleX, bottom - 2],
          ];
          return {
            kind: button.getAttribute("data-pane-action"),
            width,
            height,
            edgesHit: edges.every(([x, y]) => button.contains(document.elementFromPoint(x, y))),
          };
        }),
      }));
      measurements.push({ name, ...facts });
      writeFileSync(join(shots, "updates-action-targets.json"), `${JSON.stringify(measurements, null, 2)}\n`);
      const detail = JSON.stringify(measurements.at(-1));
      assert.equal(facts.width, width, detail);
      assert.equal(facts.height, height, detail);
      assert.equal(facts.fine, !touch, detail);
      assert.equal(facts.anyCoarse, touch, detail);
      assert.deepEqual(
        facts.targets.map((target) => target.kind),
        ["text", "icon"],
        detail,
      );
      if (compact) {
        assert.equal(facts.spacing, "3px", detail);
        assert.ok(
          facts.targets.every((target) => target.height >= 44 && target.width >= 44),
          detail,
        );
      } else {
        assert.ok(
          facts.targets.every((target) => target.height === 32),
          detail,
        );
        assert.equal(facts.targets[1].width, 32, detail);
      }
      assert.ok(
        facts.targets.every((target) => target.edgesHit),
        detail,
      );
      await page.screenshot({ path: join(shots, `updates-actions-${name}.png`) });
    } finally {
      await page.close();
    }
  }
  return measurements;
}

try {
  if (section === "native-layout") {
    const page = await browser.newPage({ viewport: { width: 430, height: 932 }, hasTouch: true, isMobile: true });
    await page.addInitScript(() => {
      window.heinzelDesktop = { mobileWorkspace: true };
    });
    await page.goto(url);
    await page.getByRole("heading", { name: "Today", exact: true }).waitFor();
    await page.locator("#splash").waitFor({ state: "hidden" });
    const trigger = page.getByRole("button", { name: "Open navigation", exact: true });
    const drawer = page.locator("dialog.mobile-navigation");
    for (const [name, width, height] of [
      ["iphone-portrait", 430, 932],
      ["iphone-landscape", 956, 440],
      ["ipad-narrow", 820, 1180],
    ]) {
      await page.setViewportSize({ width, height });
      await trigger.waitFor();
      await page.waitForFunction(() => {
        const main = document.querySelector("main");
        // The bottom bar stands exactly under 480 px; until it has come or gone the top bar still changes.
        const bar = document.querySelector("[data-phone-navigation]") !== null;
        return main && main.getBoundingClientRect().width >= innerWidth - 2 && bar === innerWidth < 480;
      });
      await toChat(page);
      const chatMenu = page.locator(".workspace-footer").getByRole("button", { name: /^Open navigation/ });
      await assertContained(page, chatMenu, name);
      assert.ok(
        await chatMenu.evaluate((button) => button.closest(".workspace-footer").querySelector("button") === button),
      );
      const rows = await Promise.all(
        [".workspace-topbar", ".workspace-tabs", ".chat-panel-header"].map((selector) =>
          page.locator(selector).first().boundingBox(),
        ),
      );
      assert.ok(
        rows.every((box, i) => box && box.height > 0 && (!i || box.y >= rows[i - 1].y + rows[i - 1].height - 1)),
        name,
      );
      assert.equal(await page.getByRole("button", { name: /^Open navigation/ }).count(), 1);
      await page.screenshot({ path: join(shots, `mobile-${name}-chat-navigation.png`) });
      await chatMenu.tap();
      await drawer.waitFor();
      await page.keyboard.press("Escape");
      await drawer.waitFor({ state: "hidden" });
      await assertContained(page, chatMenu, name);
      await backToPage(page).tap();
      await trigger.waitFor();
      await viewportFacts(page, name);
      for (const action of await page.locator(".workspace-topbar button:visible").all())
        await assertTouchTarget(action, "Compact workspace action", name);
    }
    await trigger.click();
    await drawer.waitFor();
    await page.keyboard.press("Escape");
    await drawer.waitFor({ state: "hidden" });
    await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label") === "Open navigation");
    await openTerminal(page);
    await page.getByRole("button", { name: "Full screen", exact: true }).tap();
    await page.locator(".workspace-footer").getByRole("button", { name: "Open navigation" }).tap();
    await drawer.getByRole("link", { name: "Today", exact: true }).tap();
    await drawer.waitFor({ state: "hidden" });
    await page.getByRole("tab", { name: "Page", selected: true }).waitFor();
    await toChat(page);
    await trigger.click();
    await drawer.getByRole("link", { name: "Team roster", exact: true }).click();
    await drawer.waitFor({ state: "hidden" });
    assert.equal(new URL(page.url()).pathname, "/team");
    await page.getByRole("button", { name: "More workspace actions" }).click();
    await page
      .getByRole("region", { name: "More workspace actions" })
      .getByRole("button", { name: "Open calendar" })
      .click();
    await page.getByRole("tab", { name: "Calendar", exact: true }).waitFor();
    await page.setViewportSize({ width: 1366, height: 1024 });
    await trigger.waitFor({ state: "hidden" });
    await page.locator('[data-placement="beside"]').waitFor();
    result.nativeLayout = { compact: true, widePad: true, navigation: true, calendar: true };
    await page.close();
  }

  if (section === "all" || section === "updates-actions") {
    stage("updates-actions");
    result.updateActions = await updateActionTargets();
  }
  if (nativeAudio) {
    stage("native-audio");
    result.nativeAudio = await exerciseNativeAudio({
      browser,
      url,
      shots,
      cases: phones,
      assertContained,
      assertTouchTarget,
    });
  }
  if (section === "share-chromium" || section === "share-webkit") {
    stage("phone-share");
    // A synthetic status exercises the real footer component without a plugin or a private URL.
    for (const supported of [true, false]) {
      const page = await browser.newPage({
        viewport: { width: 360, height: 780 },
        isMobile: true,
        hasTouch: true,
        serviceWorkers: "block",
      });
      await page.addInitScript((supported) => {
        localStorage.setItem("hz.onboarding", JSON.stringify({ step: "you", visited: [], closed: true }));
        window.shareProbe = { calls: 0, copied: null };
        Object.defineProperty(navigator, "share", {
          configurable: true,
          value: supported
            ? async (data) => {
                window.shareProbe.calls++;
                window.shareProbe.url = data.url;
                if (window.shareProbe.calls === 1) throw new DOMException("Cancelled", "AbortError");
                throw new Error("private detail");
              }
            : undefined,
        });
        Object.defineProperty(navigator, "clipboard", {
          configurable: true,
          value: {
            writeText: async (text) => {
              window.shareProbe.copied = text;
            },
          },
        });
      }, supported);
      const fixtureUrl = "https://workstation.tail-example.ts.net";
      const entry = {
        id: "probe:share",
        module: "probe",
        plugin: null,
        order: 1,
        refresh: 60,
        slots: { footer: true },
        problem: null,
        item: {
          text: "Share probe",
          tone: "ok",
          icon: "link",
          detail: [],
          toggle: {
            label: "Share this service",
            checked: true,
            url: fixtureUrl,
            sign_in_url: null,
            enable: { call: { method: "POST", path: "/probe/enable", read_only: false, query: {}, body: {} } },
            disable: { call: { method: "POST", path: "/probe/disable", read_only: false, query: {}, body: {} } },
          },
        },
      };
      const statusRequested = Promise.withResolvers();
      const publishStatus = Promise.withResolvers();
      await page.route("**/api/system/ui/status**", async (route) => {
        statusRequested.resolve();
        await publishStatus.promise;
        const selected = new URL(route.request().url()).searchParams.get("item");
        if (selected === entry.id) return route.fulfill({ json: [entry] });
        const response = await fetchOnce(route);
        const entries = await response.json();
        return route.fulfill({ response, json: [...entries, ...(!selected ? [entry] : [])] });
      });
      await page.goto(url);
      await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
      await statusRequested.promise;
      // Other real contributions can already require More. A held, unpublished item must have neither its
      // trigger nor an overflow entry; shell readiness alone cannot make that item actionable.
      const held = await page.evaluate(() => ({
        target: !!document.querySelector('[data-footer-content="probe:share"] button'),
        overflow: !!document.querySelector('[data-footer-part="probe:share"][data-footer-hidden="overflow"]'),
      }));
      assert.deepEqual(held, { target: false, overflow: false });
      const opening = footerPane(page, entry.id, "Share probe");
      publishStatus.resolve();
      const pane = await opening;
      const copy = pane.getByRole("button", { name: "Copy link", exact: true });
      await assertContained(page, pane, "phone: share pane");
      await page.screenshot({ path: join(shots, `mobile-${section}-${supported ? "supported" : "unsupported"}.png`) });
      if (supported) {
        const share = pane.getByRole("button", { name: "Share", exact: true });
        await assertContained(page, share, "phone: Share");
        await assertTouchTarget(share, "Share", "phone");
        assert.equal(await copy.count(), 0, "Native sharing replaces the separate Copy button");
        await share.tap();
        assert.equal(await page.evaluate(() => window.shareProbe.calls), 1);
        assert.equal(await pane.getByRole("alert").count(), 0, "Cancellation is silent");
        await copy.waitFor(); // AbortError can also mean that no share targets were available.
        await share.tap();
        await pane.getByRole("alert").getByText("Could not share the link; copy it instead.").waitFor();
        assert.equal(await page.evaluate(() => window.shareProbe.url), `${fixtureUrl}/`);
      } else {
        assert.equal(await pane.getByRole("button", { name: "Share", exact: true }).count(), 0);
      }
      await assertContained(page, copy, "phone: Copy link");
      await assertTouchTarget(copy, "Copy link", "phone");
      if (supported) await page.screenshot({ path: join(shots, `mobile-${section}-failed.png`) });
      await copy.tap();
      await page.waitForFunction((expected) => window.shareProbe.copied === expected, `${fixtureUrl}/`);
      assert.equal(
        await pane.evaluate((element) => element.scrollWidth <= element.clientWidth + 1),
        true,
        "Share controls and URL must wrap within the pane",
      );
      await page.close();
    }
    result.share = { cancellation: true, failure: true, copy: true, unsupported: true, wraps: true };
  }
  if (cases.some((spec) => spec.name === "short-landscape")) {
    stage("short-landscape-calendar");
    // The iPhone app has the whole screen: up to 440 px high in landscape, with the notch and the home indicator.
    for (const [width, height, notched] of [
      [844, 320, false],
      [874, 402, true],
      [912, 420, true],
      [932, 430, true],
      [956, 440, true],
    ]) {
      const name = `short-landscape calendar ${width} x ${height}`;
      const page = await browser.newPage({
        viewport: { width, height },
        isMobile: true,
        hasTouch: true,
        serviceWorkers: "block",
      });
      await page.addInitScript(() =>
        localStorage.setItem("hz.onboarding", JSON.stringify({ step: "you", visited: [], closed: true })),
      );
      await page.route("**/api/org/calendar-reminders-status", (route) =>
        route.fulfill({ json: { enabled: false, service: "not installed", unit: null, owner: null } }),
      );
      const now = Date.now();
      const day = 86_400_000;
      await page.route(/\/api\/org\/calendar(\?|$)/, (route) =>
        route.fulfill({
          json: {
            timezone: "UTC",
            since: new Date(now - 3 * day).toISOString(),
            until: new Date(now + 4 * day).toISOString(),
            events: [],
            problem: null,
            fix: null,
            warnings: ["The team calendar could not be read."],
          },
        }),
      );
      await page.goto(url);
      await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
      if (notched)
        await page.evaluate(() => {
          const { style } = document.documentElement;
          style.setProperty("--hz-safe-area-left", "59px");
          style.setProperty("--hz-safe-area-right", "59px");
          style.setProperty("--hz-safe-area-bottom", "21px");
        });
      await page.getByRole("button", { name: "Open calendar", exact: true }).first().click();
      const calendar = page.getByRole("tabpanel", { name: "Calendar" });
      await calendar.getByText("The team calendar could not be read.").waitFor();
      await assertShownAtRest(page, calendar, name);
      const area = calendar.locator("[data-calendar-scroll]");
      const room = await area.boundingBox();
      assert.ok(room && room.height >= 100, `${name}: too little room for the events ${JSON.stringify(room)}`);
      // The last action is reached by scrolling the panel itself, and is then whole and above the footer.
      await area.evaluate((element) => element.scrollTo({ top: element.scrollHeight }));
      const button = await calendar.getByRole("link", { name: "Notification settings" }).boundingBox();
      assert.ok(
        button && button.y >= room.y - 1 && button.y + button.height <= room.y + room.height + 1,
        `${name}: the last action is cut off ${JSON.stringify({ button, room })}`,
      );
      await assertContained(page, calendar.getByRole("button", { name: "Close calendar" }), `${name}: close`);
      await page.screenshot({ path: join(shots, `mobile-calendar-${width}x${height}.png`) });
      await page.close();
    }
  }

  for (const spec of cases) {
    stage(`viewport-${spec.name}-start`);
    const context = await browser.newContext({
      viewport: { width: spec.width, height: spec.height },
      screen: { width: spec.width, height: spec.height },
      isMobile: true,
      // Layout probes intercept provider labels; a controlling worker can bypass Playwright routes.
      serviceWorkers: "block",
      hasTouch: true,
      deviceScaleFactor: 2,
      isLandscape: spec.width > spec.height,
      colorScheme: spec.width >= 390 ? "dark" : "light",
    });
    const page = await context.newPage();
    await contributePanel(page);
    const galleryRequests = await contributeGallery(page);
    // Platform-specific CLI paths and provider names must wrap rather than widen their settings pane.
    await page.route("**/api/ai/access/list", async (route) => {
      const response = await fetchOnce(route);
      const listing = await response.json();
      listing.options.push({
        name: "mobile-overflow-probe",
        title: "AnExtremelyLongProviderNameThatMustWrapOnAPhone",
        summary: "A provider with an installation command.",
        module: "ai.access",
        plugin: null,
        in_use: false,
        status: "needs setup",
        needs: "Add the AnExtremelyLongProviderNameThatMustWrapOnAPhone client",
        setup: "client",
        detail: "",
        fix: "uv tool install an-extremely-long-provider-distribution-name-for-mobile-layout",
        models: [],
        runner: null,
        hosts: [],
        last_test: null,
      });
      await route.fulfill({ response, json: listing });
    });
    // Include advanced controls using the real isolated-profile operation.
    const expertResponse = await context.request.post(new URL("/api/system/expert/on", url).href, {
      headers: { ...ONE_CONNECTION, Authorization: `Bearer ${new URL(url).hash.slice("#token=".length)}` },
    });
    assert.ok(expertResponse.ok(), "Advanced settings must be enabled in the isolated fixture");
    // Enum display labels come from providers and can exceed a native select's intrinsic phone width.
    await page.route("**/api/system/config/show", async (route) => {
      const response = await fetchOnce(route);
      const report = await response.json();
      const backend = report.settings.find(
        (setting) => setting.section === "system.credential" && setting.key === "backend",
      );
      assert.ok(backend, "The mobile sweep must exercise the real credential backend selector");
      backend.json_schema["x-labels"] = {
        ...backend.json_schema["x-labels"],
        auto: "Automatic: the system keychain if there is one — with a provider-specific explanatory label",
      };
      if (spec.name === "narrow-portrait") {
        const sample = { section: "hz", source: "default", env: "", description: "Test a conditional setting." };
        report.settings.push(
          {
            ...sample,
            key: "conditional_mode",
            value: "private",
            default: "private",
            json_schema: { title: "Test mode", type: "string", enum: ["private", "shared"] },
          },
          {
            ...sample,
            key: "conditional_folder",
            value: null,
            default: null,
            json_schema: {
              title: "Test shared folder",
              type: "string",
              "x-when": { key: "conditional_mode", values: ["shared"] },
            },
          },
        );
      }
      await route.fulfill({ response, json: report });
    });
    let updateAvailable = false;
    let updateRequests = 0;
    // Plain or streamed: no viewport check may start an update.
    await page.route(
      (address) => ["/api/system/update", "/api/stream/system/update"].includes(address.pathname),
      (route) => {
        // Opening the pane reads the plan (a preview installs nothing); anything else would be an update.
        if (new URL(route.request().url()).searchParams.get("preview") === "true")
          return route.fulfill({
            contentType: "text/event-stream",
            body: updatePreview(updateAvailable ? "0.7.31" : "0.7.30"),
          });
        updateRequests += 1;
        return route.abort();
      },
    );
    await page.route("**/api/update-status", (route) =>
      route.fulfill({
        json: {
          current: "0.7.30",
          latest: updateAvailable ? "0.7.31" : "0.7.30",
          installed_at: "2026-01-02T12:00:00Z",
          available: updateAvailable,
          supported: true,
          checked_at: new Date().toISOString(),
          last_ok_at: new Date().toISOString(),
          check_failed: false,
          reason: null,
        },
      }),
    );
    // The automatic-update plan is pinned too: this test server runs from a source checkout, which holds updates.
    await page.route("**/api/auto-update", (route) =>
      route.request().method() === "GET"
        ? route.fulfill({
            json: {
              enabled: true,
              reason: null,
              phase: "idle",
              version: "0.7.30",
              core: null,
              plugins: {},
              seconds_left: null,
              apply_at: null,
              next_window_at: null,
              postponements: 0,
              message: null,
              holds: [],
              checked_at: new Date().toISOString(),
              core_checked: true,
              plugins_checked: true,
            },
          })
        : route.continue(),
    );
    await page.goto(url);
    await page.getByRole("heading", { name: "Today" }).waitFor();
    await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
    await page.waitForFunction(() => !document.getElementById("root")?.hasAttribute("inert"), null, { timeout: 5000 });
    stage(`viewport-${spec.name}-loaded`);
    if (spec.name === "narrow-portrait" || spec.name === "wide-landscape") {
      const fixture = {
        alert_id: "timer.version",
        right_id: "focus",
        session_id: "focus",
        name: "Pip",
        appearance: {},
        key: "timer:focus",
        what: "Focus timer",
        title: "Time's up",
        line: "Focus time is over.",
        writer: null,
        opens: "chat",
        route: "/heinzel",
        at: "2027-01-01T10:00:00Z",
        notice: null,
        before: [],
        more: 0,
        screen: { detail: "Stand up and stretch before your next session.", show_open: false, choose_snooze: true },
      };
      let active = true;
      const alertsUrl = "**/api/heinzel/alerts";
      const answerUrl = "**/api/heinzel/answer-alerts";
      await page.route(alertsUrl, (route) =>
        route.fulfill({ json: { up: active ? [fixture] : [], next: null, hide_titles: false } }),
      );
      await page.route(answerUrl, (route) => {
        assert.deepEqual(route.request().postDataJSON(), {
          alert_ids: [fixture.alert_id],
          answer: "later",
          minutes: 5,
        });
        active = false;
        return route.fulfill({ json: { up: [], next: null, hide_titles: false } });
      });
      await page.evaluate(() => window.dispatchEvent(new Event("hz:notices")));
      const overlay = page.getByRole("alertdialog");
      const choose = overlay.getByRole("combobox", { name: "Snooze duration" });
      await choose.selectOption("5");
      const snooze = overlay.getByRole("button", { name: "Snooze", exact: true });
      await assertTouchTarget(choose, "snooze duration", spec.name);
      await assertContained(page, snooze, spec.name);
      await assertContained(page, overlay.getByText(fixture.screen.detail), spec.name);
      assert.equal(await overlay.getByRole("button", { name: "Open", exact: true }).count(), 0);
      await page.screenshot({ path: join(shots, `mobile-${spec.name}-custom-alert.png`) });
      await snooze.tap();
      await overlay.waitFor({ state: "hidden" });
      await page.unroute(alertsUrl);
      await page.unroute(answerUrl);
    }
    const facts = await viewportFacts(page, spec.name);
    if (facts.shellClientHeight !== undefined) {
      assert.ok(facts.shellClientHeight <= facts.height, `${spec.name}: shell exceeds the viewport height`);
    }

    // Long phone pages scroll under the header and footer, which stay visible and usable.
    const scrollSelector = await page.evaluate(() =>
      getComputedStyle(document.querySelector(".workspace-scroll")).overflowY === "auto" ? ".workspace-scroll" : "main",
    );
    const scroller = page.locator(scrollSelector);
    const topbar = page.locator(".workspace-topbar");
    const footer = page.locator("footer").last();
    await page.locator("main").evaluate((main) => {
      const probe = document.createElement("div");
      probe.id = "mobile-scroll-probe";
      probe.style.height = "1500px";
      main.append(probe);
    });
    const beforeScroll = { top: await topbar.boundingBox(), bottom: await footer.boundingBox() };
    const moved = await scroller.evaluate((element) => {
      element.scrollTop = 600;
      return element.scrollTop;
    });
    assert.ok(moved > 0, `${spec.name}: page did not scroll`);
    const afterScroll = { top: await topbar.boundingBox(), bottom: await footer.boundingBox() };
    assert.ok(beforeScroll.top && beforeScroll.bottom && afterScroll.top && afterScroll.bottom);
    assert.ok(await topbar.isVisible(), `${spec.name}: header is hidden while scrolling`);
    assert.ok(await footer.isVisible(), `${spec.name}: footer is hidden while scrolling`);
    assert.ok(Math.abs(afterScroll.top.y - beforeScroll.top.y) <= 1, `${spec.name}: header moved while scrolling`);
    assert.ok(
      Math.abs(afterScroll.bottom.y - beforeScroll.bottom.y) <= 1,
      `${spec.name}: footer moved while scrolling`,
    );
    assert.ok(afterScroll.top.y >= 0 && afterScroll.bottom.y + afterScroll.bottom.height <= spec.height + 1);
    await page.getByRole("button", { name: "Today", exact: true }).click();
    assert.ok(await page.getByRole("menu").isVisible(), `${spec.name}: header menu is unreachable`);
    await page.keyboard.press("Escape");
    await page.screenshot({ path: join(shots, `mobile-${spec.name}-sticky-scroll.png`) });
    await page.locator("#mobile-scroll-probe").evaluate((element) => element.remove());
    await scroller.evaluate((element) => {
      element.scrollTop = 0;
    });

    if (spec.width < 480) {
      const drawer = page.getByRole("dialog", { name: "Main", exact: true });
      for (const name of ["My profile", "Settings"]) {
        await page.getByRole("button", { name: /^Open navigation/ }).tap();
        await drawer.waitFor();
        const shortcut = drawer.getByRole("link", { name, exact: true });
        await assertContained(page, shortcut, name);
        const box = await assertTouchTarget(shortcut, name, spec.name);
        assert.ok(box.width >= 44 && box.height >= 44, `${spec.name}: ${name} target`);
        if (name === "My profile")
          await page.screenshot({ path: join(shots, `mobile-${spec.name}-account-links.png`) });
        await shortcut.tap();
        await drawer.waitFor({ state: "hidden" });
        await page.getByRole(name === "Settings" ? "dialog" : "heading", { name, exact: true }).waitFor();
      }
      await page.getByRole("button", { name: "Close settings" }).tap();
      await page.getByRole("dialog", { name: "Settings", exact: true }).waitFor({ state: "hidden" });
    }

    // The whole navigation is touch reachable: in the drawer on a phone, else in the collapsed rail.
    if (await hasDrawer(page)) await openNavigation(page);
    const navigation = page.getByRole("navigation", { name: "Main" });
    const destinations = await navigation
      .getByRole("link")
      .evaluateAll((links) => links.map((link) => link.getAttribute("href")));
    const navLink = navigation.getByRole("link", { name: "Heinzelmännchen" });
    const navTarget = await assertTouchTarget(navLink, "navigation link", spec.name);
    await navLink.click();
    await page.getByRole("heading", { name: "Heinzelmännchen", exact: true }).waitFor();
    await page.screenshot({ path: join(shots, `mobile-${spec.name}-navigation.png`) });

    // Exercise every everyday navigation screen at this phone size, beyond just the Home shell.
    const visitedRoutes = new Set([...destinations, ...routePaths]);
    stage(`viewport-${spec.name}-routes`);
    for (const destination of visitedRoutes) {
      const clearCrew = destination === "/contracts" ? await installCrew(page) : null;
      await page.goto(`${new URL(destination, url).href}${new URL(url).hash}`);
      await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
      await page.locator("main").waitFor();
      if (clearCrew) {
        await showCrew(page);
        await clearCrew();
      }
      for (const detail of await page
        .locator('main a[href^="/contracts/"]')
        .evaluateAll((links) => links.map((link) => link.getAttribute("href"))))
        visitedRoutes.add(detail);
      const horizontal = await page.evaluate(() => ({
        width: innerWidth,
        content: document.documentElement.scrollWidth,
      }));
      assert.ok(horizontal.content <= horizontal.width + 1, `${spec.name}: ${destination} overflows horizontally`);
      if (destination === "/doctor") {
        // Process activity (ADR 0184): its heading is there and the three window choices are real touch targets.
        const activity = page.locator("[data-process-activity]");
        await activity.getByRole("heading", { name: "Process activity" }).waitFor();
        const choices = activity.locator("fieldset label");
        await choices.first().waitFor({ timeout: 15_000 });
        assert.equal(await choices.count(), 3, `${spec.name}: the window switch has three choices`);
        for (const [index, name] of ["1 min", "5 min", "1 hour"].entries())
          await assertTouchTarget(choices.nth(index), `process activity window ${name}`, spec.name);
      }
    }
    // The account menu is a portal/popover anchored at the bottom edge on phones; keep its full box visible.
    if (await hasDrawer(page)) await openNavigation(page);
    const accountButton = page.getByRole("button", { name: /Mira/ });
    await assertTouchTarget(accountButton, "account menu button", spec.name);
    await accountButton.click();
    const menu = page.getByRole("menu");
    await menu.waitFor();
    const menuBox = await menu.boundingBox();
    assert.ok(menuBox, `${spec.name}: account menu has no box`);
    assert.ok(
      menuBox.x >= 0 && menuBox.y >= 0,
      `${spec.name}: account menu starts outside viewport: ${JSON.stringify(menuBox)}`,
    );
    assert.ok(
      menuBox.x + menuBox.width <= spec.width + 1,
      `${spec.name}: account menu exceeds viewport width: ${JSON.stringify(menuBox)}`,
    );
    assert.ok(
      menuBox.y + menuBox.height <= spec.height + 1,
      `${spec.name}: account menu exceeds viewport height: ${JSON.stringify(menuBox)}`,
    );
    await page.screenshot({ path: join(shots, `mobile-${spec.name}-account-menu.png`) });
    const settingsItem = menu.getByRole("menuitem", { name: "Settings" });
    const settingsTarget = await assertTouchTarget(settingsItem, "Settings menu item", spec.name);
    await settingsItem.click();
    await page.getByRole("dialog", { name: "Settings", exact: true }).waitFor();
    const settingsDialog = page.getByRole("dialog", { name: "Settings", exact: true });
    await assertContained(page, settingsDialog, `${spec.name}: settings`);
    await assertContained(
      page,
      settingsDialog.getByRole("button", { name: "Close settings" }),
      `${spec.name}: settings close`,
    );
    const searchField = page.getByRole("searchbox", { name: "Filter settings" });
    const settingsFont = await searchField.evaluate((element) => ({
      fontSize: getComputedStyle(element).fontSize,
      parentFontSize: getComputedStyle(element.parentElement).fontSize,
      coarse: matchMedia("(pointer: coarse)").matches,
      anyCoarse: matchMedia("(any-pointer: coarse)").matches,
      hover: matchMedia("(hover: hover)").matches,
      width: innerWidth,
      touchPoints: navigator.maxTouchPoints,
    }));
    writeFileSync(join(shots, "settings-font.json"), `${JSON.stringify(settingsFont, null, 2)}\n`);
    console.error(`MOBILE_SETTINGS_FONT:${JSON.stringify({ viewport: spec.name, ...settingsFont })}`);
    await page.screenshot({ path: join(shots, `mobile-${spec.name}-settings-font.png`) });
    assert.ok(
      Number.parseFloat(settingsFont.fontSize) >= 16,
      `${spec.name}: focused phone form text must not trigger Safari zoom: ${JSON.stringify(settingsFont)}`,
    );
    await page.screenshot({ path: join(shots, `mobile-${spec.name}-settings.png`) });
    if (spec.name === "narrow-portrait") {
      await searchField.fill("conditional setting");
      const selection = settingsDialog.getByLabel("Test mode", { exact: true });
      const folder = settingsDialog.getByLabel("Test shared folder", { exact: true });
      await selection.waitFor();
      assert.equal(await folder.count(), 0, "inactive settings stay out of mobile search");
      await selection.selectOption("shared");
      await folder.waitFor();
      await settingsDialog.getByRole("button", { name: "Discard", exact: true }).click();
      await folder.waitFor({ state: "hidden" });
      await searchField.clear();
    }
    await settingsDialog.getByRole("button", { name: "Appearance", exact: true }).click();
    const settingsPages = await settingsDialog
      .getByLabel("Settings page", { exact: true })
      .locator("option")
      .evaluateAll((options) =>
        options
          .filter((option) => option.value)
          .map((option) => ({ id: option.value, title: option.textContent.trim() })),
      );
    assert.ok(settingsPages.length > 5, `${spec.name}: the complete settings registry must be exercised`);
    stage(`viewport-${spec.name}-settings`);
    for (const settingsPage of settingsPages) {
      if (spec.width < 640)
        await settingsDialog.getByLabel("Settings page", { exact: true }).selectOption(settingsPage.id);
      else
        await settingsDialog
          .getByRole("navigation", { name: "Settings", exact: true })
          .getByRole("button", { name: settingsPage.title, exact: true })
          .click();
      await assertContained(page, settingsDialog, `${spec.name}: settings ${settingsPage.id}`);
      if (settingsPage.id === "plugins") await exercisePluginGallery(page, galleryRequests, shots, spec.name);
      if (settingsPage.id === "web-server") {
        const restart = settingsDialog.getByRole("button", { name: "Restart web server", exact: true });
        await assertTouchTarget(restart, "Restart web server", spec.name);
        await restart.click();
        const confirmation = settingsDialog.getByRole("alertdialog", { name: "Restart web server", exact: true });
        await assertContained(page, confirmation, `${spec.name}: web server restart confirmation`);
        assert.match(await confirmation.textContent(), /This page reconnects for you/);
        await page.screenshot({ path: join(shots, `mobile-${spec.name}-web-server-confirmation.png`) });
        await confirmation.getByRole("button", { name: "Cancel", exact: true }).click();
        await confirmation.waitFor({ state: "hidden" });
      }
      if (settingsPage.id === "credentials") {
        await settingsDialog
          .locator("option")
          .filter({
            hasText: "Automatic: the system keychain if there is one — with a provider-specific explanatory label",
          })
          .waitFor({ state: "attached" });
      }
      const content = settingsDialog.locator("[data-settings-content]");
      await content.evaluate((element) => {
        element.scrollTop = element.scrollHeight;
      });
      const sizing = await content.evaluate((element) => ({
        width: element.clientWidth,
        content: element.scrollWidth,
      }));
      assert.ok(
        sizing.content <= sizing.width + 1,
        `${spec.name}: settings ${settingsPage.id} clips horizontally ${JSON.stringify(sizing)}`,
      );
      await page.screenshot({
        path: join(shots, `mobile-${spec.name}-settings-${settingsPage.id.replaceAll(/[^a-z0-9-]/gi, "-")}.png`),
      });
    }

    // A phone closes the dialog with a touch. A mouse click would leave Playwright's pointer hovering the top-right
    // corner, where the Audio rail's trigger sits once the dialog is gone, and open its hover preview over the footer.
    await page.getByRole("button", { name: "Close settings" }).tap();

    // Every footer pane must fit, including the wide release notes and controls moved into More.
    for (const [id, label] of [["@version", /^v/]]) {
      const pane = await footerPane(page, id, label);
      await assertContained(page, pane, `${spec.name}: ${id}`);
      await page.screenshot({ path: join(shots, `mobile-${spec.name}-${id.slice(1)}.png`) });
      await dismissFooterPanes(page);
    }
    const updatePane = await footerPane(page, "@updates", "Everything is up to date · 0.7.30");
    await assertContained(page, updatePane, `${spec.name}: update pane`);
    await updatePane.getByText(/^Last checked .+ · Heinzelmännchen and plugins$/).waitFor();
    await updatePane.getByRole("button", { name: "Update anyway…", exact: true }).waitFor();
    await updatePane.getByText(/^Last installed:/).waitFor();
    await page.screenshot({ path: join(shots, `mobile-${spec.name}-updates.png`) });
    await dismissFooterPanes(page);
    updateAvailable = true;
    // The footer's label and its fit depend on this answer, so tap only once the footer shows it.
    const updateAnswered = page.waitForResponse("**/api/update-status");
    await page.goto(url);
    await page.getByRole("heading", { name: "Today" }).waitFor();
    await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
    const availablePane = await footerPane(page, "@updates", "You have 0.7.30 · 0.7.31 is waiting", updateAnswered);
    await assertContained(page, availablePane, `${spec.name}: available update pane`);
    await availablePane.getByText(/^Last installed:/).waitFor();
    await assertTouchTarget(
      availablePane.getByRole("button", { name: "Install 0.7.31 now…", exact: true }),
      "update action",
      spec.name,
    );
    assert.equal(updateRequests, 0, `${spec.name}: inspecting the update must not start installation`);
    await page.screenshot({ path: join(shots, `mobile-${spec.name}-update-available.png`) });
    await dismissFooterPanes(page);
    updateAvailable = false;
    await page.goto(url);
    await page.getByRole("heading", { name: "Today" }).waitFor();
    await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
    await page.getByRole("button", { name: /^Notifications/ }).click();
    const notifications = page.getByRole("region", { name: "Notifications", exact: true });
    await assertContained(page, notifications, `${spec.name}: notifications`);
    await page.getByRole("button", { name: "Close notifications" }).click();
    await page.getByRole("button", { name: "Search", exact: true }).click();
    const search = page.getByRole("dialog", { name: /^Search navigation/ });
    await assertContained(page, search, `${spec.name}: search`);
    const searchInput = search.getByRole("combobox");
    await searchInput.fill("unmatched-search-probe");
    await search.getByText("Nothing matches.").waitFor();
    const clearSearch = search.getByRole("button", { name: "Clear search" });
    await assertTouchTarget(clearSearch, "clear search button", spec.name);
    await clearSearch.tap();
    assert.equal(await searchInput.inputValue(), "", `${spec.name}: search cleared`);
    assert.ok(await searchInput.evaluate((element) => element === document.activeElement));
    await clearSearch.waitFor({ state: "hidden" });
    await page.keyboard.press("Escape");

    // The home chat opens automatically. Check the composer is inside the screen and can be focused by touch.
    await page.goto(url);
    await page.getByRole("heading", { name: "Today" }).waitFor();
    await page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
    // Both sides of the workspace: full navigation, top menu, chat switcher and terminal menus/full screen.
    await openNavigation(page);
    await assertContained(
      page,
      page.getByRole("navigation", { name: "Main" }),
      `${spec.name}: expanded left navigation`,
    );
    await closeNavigation(page);
    if (await hasDrawer(page)) await assertQuickNavigation(page, spec.name);
    await page.locator(".workspace-topbar").getByRole("button", { name: "Today", exact: true }).click();
    await assertContained(page, page.getByRole("menu"), `${spec.name}: screen menu`);
    await page.keyboard.press("Escape");
    const initialChatTab = page.getByRole("tab", { name: "Chat", exact: true });
    // Every phone viewport puts the chat below the page: wait for its tab instead of reading it once.
    await initialChatTab.click();
    // A private fixture suggestion stays inert until the person selects it and saves the profile;
    // it is served before the Heinzel exists, so its chat reads it from the start.
    await page.route("**/api/heinzel/latest-profile-proposal?*", async (route) => {
      const session = new URL(route.request().url()).searchParams.get("session_id");
      await route.fulfill({
        json: {
          session_id: session,
          request_id: "mobile-look",
          expected_revision: 1,
          name: "Mira",
          appearance: { age: "grown", build: "regular", shirt: "teal", accessories: [] },
          status: "proposed",
          preview_sha256: "a".repeat(64),
        },
      });
    });
    // Every chat is with a Heinzel (ADR 0157): a fresh profile meets its first one in the chat, then talks to it.
    const meetFirst = page.getByRole("button", { name: "Choose a name and a look first", exact: true });
    const heinzelComposer = page.getByRole("textbox", { name: /^Message / });
    await meetFirst.or(heinzelComposer).first().waitFor({ timeout: 30_000 });
    if (await meetFirst.isVisible()) {
      await meetFirst.click();
      const start = page.getByRole("button", { name: "Start", exact: true });
      await assertContained(page, start, `${spec.name}: first start`);
      await page.screenshot({ path: join(shots, `mobile-${spec.name}-first-start.png`) });
      await start.click();
    }
    await heinzelComposer.waitFor({ timeout: 30_000 });
    await page.getByRole("button", { name: /\. Switch Heinzel$/ }).click();
    await assertContained(
      page,
      page.getByRole("dialog", { name: "Your Heinzels", exact: true }),
      `${spec.name}: chat switcher`,
    );
    await page.keyboard.press("Escape");
    await heinzelComposer.fill("A draft to keep.");
    await showPage(page);
    await openTerminal(page);
    const terminal = page.getByRole("region", { name: "Terminal", exact: true });
    await terminal.waitFor();
    const below = (await page.locator('[data-placement="below"]').count()) > 0;
    if (below) await assertShownAtRest(page, terminal, `${spec.name}: opened terminal`);
    await assertContained(page, terminal, `${spec.name}: terminal`);
    await terminal.evaluate((element) => {
      window.mobileTerminal = element;
    });
    await page.evaluate(() => {
      history.pushState({}, "", "?panel=specimen:inspector");
      dispatchEvent(new PopStateEvent("popstate"));
    });
    await assertContained(
      page,
      page.getByRole("region", { name: "Specimen", exact: true }).getByRole("button", { name: "Close Specimen" }),
      `${spec.name}: world contributed header with chat and terminal open`,
    );
    if ((await page.locator('[data-placement="below"]').count()) > 0) {
      const scrollArea = page.locator(".workspace-scroll");
      const headerBefore = await topbar.boundingBox();
      const footerBefore = await footer.boundingBox();
      // The app's own smooth scroll to the panel, its panel follower and late content above it can still move the
      // panel; measure only a layout that held still for a few frames, before and after scrolling to the end.
      await settledScroll(page);
      await scrollArea.evaluate((element) => {
        element.scrollTop = element.scrollHeight;
      });
      const settled = await settledScroll(page);
      const headerAfter = await topbar.boundingBox();
      const footerAfter = await footer.boundingBox();
      assert.ok(await topbar.isVisible(), `${spec.name}: header hidden with Specimen selected`);
      assert.ok(headerBefore && headerAfter && footerBefore && footerAfter);
      assert.ok(Math.abs(headerBefore.y - headerAfter.y) <= 1, `${spec.name}: header moved in Specimen`);
      assert.ok(Math.abs(footerBefore.y - footerAfter.y) <= 1, `${spec.name}: footer moved in Specimen`);
      const end = await page
        .locator('[data-placement="below"]')
        .evaluate((element) => element.getBoundingClientRect().bottom);
      assert.ok(
        end <= footerAfter.y + 1,
        `${spec.name}: panel bottom is covered by footer ${JSON.stringify({ end, footer: footerAfter.y, settled })}`,
      );
    }
    await toChat(page);
    if (await backToPage(page).isVisible()) {
      // The chat follows the shared toolbar and tabs.
      await assertContained(page, topbar, `${spec.name}: shared toolbar`);
      await assertContained(page, footer, `${spec.name}: footer below chat`);
      await assertContained(page, backToPage(page), `${spec.name}: the way back to the page`);
    } else {
      assert.ok(await topbar.isVisible(), `${spec.name}: header hidden beside the chat`);
      const chatFooter = await footerPane(page, "@version", /^v/);
      await assertContained(page, chatFooter, `${spec.name}: footer in chat`);
      await dismissFooterPanes(page);
    }
    assert.equal(await heinzelComposer.inputValue(), "A draft to keep.");
    await showPage(page);
    assert.ok(await topbar.isVisible(), `${spec.name}: header gone after the chat`);
    await page
      .getByRole("tablist", { name: "Workspace panels" })
      .getByRole("tab", { name: "Terminal", exact: true })
      .click();
    assert.ok(
      await terminal.evaluate((element) => element === window.mobileTerminal),
      "switching panels must preserve the terminal instance",
    );
    await terminal.getByRole("button", { name: "Terminal options", exact: true }).click();
    const terminalMenu = page.getByRole("menu");
    await assertContained(page, terminalMenu, `${spec.name}: terminal options`);
    await terminalMenu.getByRole("menuitem", { name: /^Cursor style/ }).click();
    await assertContained(page, terminalMenu, `${spec.name}: expanded terminal options`);
    await page.keyboard.press("Escape");
    await terminal.getByRole("button", { name: "Full screen", exact: true }).click();
    await assertContained(page, terminal, `${spec.name}: full-screen terminal`);
    await assertContained(page, footer, `${spec.name}: footer in full-screen terminal`);
    await terminal.getByRole("button", { name: "Leave full screen", exact: true }).click();
    const terminalFooter = await footerPane(page, "@version", /^v/);
    await assertContained(page, terminalFooter, `${spec.name}: footer after full screen`);
    await dismissFooterPanes(page);
    await terminal.getByRole("button", { name: "Close the terminal", exact: true }).click();
    // Below the page the chat is left, not closed: its way back brings the page.
    const leaveChat = async () => {
      if (!below) await page.getByRole("button", { name: "Close the chat", exact: true }).first().click();
      await showPage(page);
    };
    await leaveChat();
    // Below the page its tab shows it again; beside the page the header's button opens it.
    const openChat = async () => {
      if (below) await toChat(page);
      else await page.getByRole("button", { name: "Chat with your Heinzelmännchen", exact: true }).click();
    };
    if (below) {
      // It has the whole screen at once and nothing scrolls to it, also when the keyboard or a resize comes right then.
      await openChat();
      await heinzelComposer.focus();
      await openVisualKeyboard(page);
      await assertShownAtRest(page, heinzelComposer, `${spec.name}: composer after the keyboard opened with the chat`);
      await closeVisualKeyboard(page);
      await leaveChat();
      await openChat();
      await page.evaluate(() => window.dispatchEvent(new Event("resize")));
      const openedChat = page.getByRole("tabpanel", { name: "Chat" });
      await assertShownAtRest(page, openedChat, `${spec.name}: chat after a resize as it opened`);
      await leaveChat();
    }
    await openChat();
    const composer = heinzelComposer;
    await composer.waitFor();
    await composer.fill("");
    // Opening the chat scrolls the workspace to it, smoothly: measure where the composer comes to rest.
    await scrollSettled(composer);
    if (below) await assertShownAtRest(page, page.getByRole("tabpanel", { name: "Chat" }), `${spec.name}: opened chat`);
    const composerBox = await composer.boundingBox();
    assert.ok(composerBox, `${spec.name}: composer has no box`);
    assert.ok(
      composerBox.x >= 0 && composerBox.y >= 0,
      `${spec.name}: composer starts outside viewport: ${JSON.stringify(composerBox)}`,
    );
    assert.ok(
      composerBox.x + composerBox.width <= spec.width + 1,
      `${spec.name}: composer exceeds viewport width: ${JSON.stringify(composerBox)}`,
    );
    assert.ok(
      composerBox.y + composerBox.height <= spec.height + 1,
      `${spec.name}: composer exceeds viewport height: ${JSON.stringify(composerBox)}`,
    );
    await composer.tap();
    assert.equal(
      await composer.evaluate((element) => element === document.activeElement),
      true,
      `${spec.name}: composer did not receive touch focus`,
    );
    const visualViewportAfterFocus = await page.evaluate(() =>
      window.visualViewport
        ? {
            width: window.visualViewport.width,
            height: window.visualViewport.height,
            scale: window.visualViewport.scale,
          }
        : null,
    );
    assert.ok(visualViewportAfterFocus, `${spec.name}: visualViewport API is required for this emulation check`);
    // Pin a footer pane through the safe-area change so its open state is deterministic while the Page tab is next.
    if (spec.name === "short-landscape") {
      await showPage(page);
      const versionTrigger = page.locator('[data-footer-content="@version"] button').first();
      if (!(await versionTrigger.isVisible())) await page.locator('[data-footer-content="@more"] button').click();
      await versionTrigger.tap();
      await page.getByRole("region", { name: /^v\d/ }).waitFor({ state: "visible" });
    }
    // Simulate the reduced visual viewport a software keyboard creates, and inject a representative iPhone safe
    // area. Chromium does not expose iOS Safari's keyboard or hardware insets, so this verifies our layout response.
    await page.evaluate(() => {
      const root = document.documentElement;
      root.style.setProperty("--hz-safe-area-top", "47px");
      root.style.setProperty("--hz-safe-area-right", "0px");
      root.style.setProperty("--hz-safe-area-bottom", "34px");
      root.style.setProperty("--hz-safe-area-left", "0px");
    });
    const safePadding = await page.getByTestId("app-shell").evaluate((element) => {
      const style = getComputedStyle(element);
      return { top: style.paddingTop, bottom: style.paddingBottom };
    });
    assert.equal(safePadding.top, "47px", `${spec.name}: shell must respect the top safe area`);
    assert.equal(safePadding.bottom, "34px", `${spec.name}: shell must respect the home-indicator safe area`);
    if (spec.name === "short-landscape")
      assert.ok(
        await page.getByRole("region", { name: /^v\d/ }).isVisible(),
        "pinned footer pane should remain open through the layout change",
      );
    await showPage(page);
    await page.getByRole("button", { name: /^Notifications/ }).click();
    const safeNotices = page.getByRole("region", { name: "Notifications", exact: true });
    const safeBox = await assertContained(page, safeNotices, `${spec.name}: safe-area notifications`);
    assert.ok(
      safeBox.y >= 47 && safeBox.y + safeBox.height <= spec.height - 34 + 1,
      `${spec.name}: notifications must respect device safe areas`,
    );
    await page.getByRole("button", { name: "Close notifications" }).click();
    await toChat(page);
    await composer.scrollIntoViewIfNeeded();
    await composer.tap();
    await page.setViewportSize({ width: spec.width, height: Math.max(240, spec.height - 180) });
    await page.waitForTimeout(100);
    const keyboardComposerBox = await composer.boundingBox();
    const reducedViewportHeight = await page.evaluate(() => window.visualViewport?.height ?? innerHeight);
    assert.ok(
      keyboardComposerBox && keyboardComposerBox.y + keyboardComposerBox.height <= reducedViewportHeight + 1,
      `${spec.name}: composer must remain visible after a keyboard-sized viewport reduction: ${JSON.stringify({ keyboardComposerBox, reducedViewportHeight })}`,
    );
    const keyboardViewport = await page.evaluate(() => ({
      visual: window.visualViewport?.height,
      layout: innerHeight,
      offsetTop: window.visualViewport?.offsetTop,
      shell: document.querySelector('[data-testid="app-shell"]')?.getBoundingClientRect().toJSON(),
    }));
    assert.equal(
      keyboardViewport.visual,
      keyboardViewport.layout,
      `${spec.name}: emulated visual viewport should track the resized layout viewport`,
    );
    assert.ok(
      keyboardComposerBox && keyboardComposerBox.y >= (keyboardViewport.offsetTop ?? 0),
      `${spec.name}: composer is above the visual viewport`,
    );
    await page.screenshot({ path: join(shots, `mobile-${spec.name}-chat.png`) });
    result.cases.push({
      ...spec,
      viewport: facts,
      settingsFont,
      accountMenu: menuBox,
      targets: { navigation: navTarget, settings: settingsTarget },
      composer: composerBox,
      navigationSettingsChat: true,
      routes: [...visitedRoutes],
      settingsPages: settingsPages.map((entry) => entry.id),
      visualViewportAfterFocus,
      safeAreaPadding: safePadding,
      keyboardReducedViewportComposer: keyboardComposerBox,
      keyboardViewport,
      touch: context.pages()[0].viewportSize(),
    });
    // Unlike setViewportSize, this keyboard probe shrinks only visualViewport, as Safari's keyboard does.
    await page.setViewportSize({ width: spec.width, height: spec.height });
    await openVisualKeyboard(page);
    await assertContained(page, composer, `${spec.name}: visual-only keyboard composer`);
    await closeVisualKeyboard(page);
    await assertChatKeepsPlace(page, spec.name);
    await heinzelComposer.fill("Keep my notes current.");
    // The composer is one row that fits the phone: the message field and Send side by side.
    await assertContained(page, page.getByLabel(/^Message /), `${spec.name}: Heinzel composer`);
    await assertContained(page, page.getByRole("button", { name: "Send" }), `${spec.name}: Heinzel send`);
    // The suggestion waits inside the Heinzel, under "Customize"; Take it applies it at once, with Undo.
    await openDetails(page, { show: "page" });
    const look = page.locator("main");
    const useSuggestion = look.getByRole("button", { name: "Take it" });
    // Opening the page can still be scrolling it to the top. Let that navigation finish before revealing the button.
    await scrollSettled(useSuggestion, { scrollend: false });
    await assertContained(page, useSuggestion, `${spec.name}: suggested identity review`);
    // Viewport bounds alone miss a sticky header or footer covering the tap target.
    assert.ok(
      await useSuggestion.evaluate((button) => {
        const { left, top, width, height } = button.getBoundingClientRect();
        return button.contains(document.elementFromPoint(left + width / 2, top + height / 2));
      }),
      `${spec.name}: the center of the suggested identity button must receive the tap`,
    );
    await useSuggestion.click();
    await look.getByRole("button", { name: "Undo" }).waitFor();
    await look.getByRole("button", { name: /^Change .+ look$/ }).click();
    await look.getByRole("radio", { name: "Shirt", exact: true }).click();
    await assertContained(page, look.getByRole("radiogroup", { name: "Shirt" }), `${spec.name}: shirt colour swatches`);
    await look.getByRole("heading", { level: 1, name: "Inside Mira" }).waitFor();
    await page.screenshot({ path: join(shots, `mobile-${spec.name}-suggested-identity.png`) });
    // A real visual viewport zoom exercises fixed panels independently of layout viewport size.
    await page.goto(`${url.split("#")[0]}?settings=hz${new URL(url).hash}`);
    if (!useWebKit) {
      const session = await context.newCDPSession(page);
      await session.send("Emulation.setPageScaleFactor", { pageScaleFactor: 1.4 });
      assert.ok(await page.evaluate(() => visualViewport.scale > 1 && visualViewport.width < innerWidth));
      const zoomedSettings = page.getByRole("dialog", { name: "Settings", exact: true });
      await assertContained(page, zoomedSettings, `${spec.name}: zoomed settings`);
      await session.send("Emulation.setPageScaleFactor", { pageScaleFactor: 1 });
      await session.detach();
    }
    stage(`viewport-${spec.name}-cleanup`);
    await page.unrouteAll({ behavior: "wait" });
    await context.close();
    stage(`viewport-${spec.name}-done`);
  }
  if (runPhone) {
    stage("phone-scroll");
    // Header actions navigate within the shared phone scroller, without requiring a manual swipe.
    const scrollPage = await browser.newPage({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
      serviceWorkers: "block",
    });
    await scrollPage.addInitScript(() => {
      localStorage.setItem("hz.onboarding", JSON.stringify({ step: "you", visited: [], closed: true }));
      const scroll = Element.prototype.scrollTo;
      window.workspaceScrollCalls = [];
      window.workspaceTimers = { started: [], cleared: [] };
      const startTimer = window.setTimeout.bind(window);
      const clearTimer = window.clearTimeout.bind(window);
      window.setTimeout = (callback, delay, ...args) => {
        const id = startTimer(callback, delay, ...args);
        if (delay === 1200) window.workspaceTimers.started.push(id);
        return id;
      };
      window.clearTimeout = (id) => {
        window.workspaceTimers.cleared.push(id);
        return clearTimer(id);
      };
      Element.prototype.scrollTo = function (...args) {
        if (this.classList.contains("workspace-scroll")) window.workspaceScrollCalls.push(args[0]);
        return scroll.apply(this, args);
      };
    });
    await contributePanel(scrollPage, { delay: 350 });
    await scrollPage.goto(url);
    await scrollPage.getByRole("heading", { name: "Today" }).waitFor();
    await scrollPage.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
    const workspaceScroll = scrollPage.locator(".workspace-scroll");
    const atPanel = async (id) => {
      await scrollPage
        .waitForFunction(
          (id) => {
            const box = document.querySelector(".workspace-scroll");
            const panel = document.querySelector('[data-placement="below"]');
            return (
              panel?.getAttribute("data-active") === id &&
              box &&
              Math.abs(box.scrollTop - Math.min(panel.offsetTop, box.scrollHeight - box.clientHeight)) < 2
            );
          },
          id,
          { timeout: 5000 },
        )
        .catch(async (error) => {
          // Say which half failed: the selected panel, or where the workspace stopped against where the panel is now.
          const state = await scrollPage.evaluate(() => {
            const box = document.querySelector(".workspace-scroll");
            const panel = document.querySelector('[data-placement="below"]');
            return {
              active: panel?.getAttribute("data-active") ?? null,
              scrollTop: box?.scrollTop,
              panelTop: panel?.offsetTop,
              scrollHeight: box?.scrollHeight,
              clientHeight: box?.clientHeight,
              scrolls: window.workspaceScrollCalls,
            };
          });
          throw new Error(`${error.message}\nWorkspace state: ${JSON.stringify(state)}`);
        });
    };
    const atPage = async () => {
      await scrollPage.waitForFunction(
        () => {
          const box = document.querySelector(".workspace-scroll");
          return box && box.scrollTop < 2 && document.querySelector('[data-active="page"]');
        },
        null,
        { timeout: 5000 },
      );
    };
    const lastScroll = async () => scrollPage.evaluate(() => window.workspaceScrollCalls.at(-1));
    await pressHeaderAction(scrollPage, "Specimen");
    await scrollPage.getByRole("heading", { name: "Specimen", exact: true }).waitFor();
    await atPanel("specimen:inspector");
    assert.equal((await lastScroll()).behavior, "smooth", "contributed header scrolls smoothly");
    await workspaceScroll.evaluate((element) => {
      element.scrollTop = 0;
    });
    await pressHeaderAction(scrollPage, "Specimen");
    await atPanel("specimen:inspector");
    assert.equal((await lastScroll()).behavior, "smooth", "repeated panel selection scrolls again");
    const startTop = await workspaceScroll.evaluate((element) => element.scrollTop);
    await scrollPage.getByRole("tab", { name: "Specimen", exact: true }).focus();
    // Observe before Home: driver round trips may outlast the native animation.
    // Only actual owning-scroller events after one trusted Home can satisfy the
    // original intermediate-position predicate, within its original 5000ms budget.
    await workspaceScroll.evaluate((box, start) => {
      let settle;
      let timer;
      let deadline = 0;
      let done = false;
      const samples = [];
      const result = new Promise((resolve) => {
        settle = resolve;
      });
      const finish = (intermediate = false) => {
        if (done) return;
        done = true;
        window.removeEventListener("keydown", onHome, true);
        box.removeEventListener("scroll", onScroll);
        clearTimeout(timer);
        settle({ intermediate, samples });
      };
      const onScroll = (event) => {
        if (!event.isTrusted || !deadline || performance.now() > deadline) return;
        const top = box.scrollTop;
        if (samples.length < 32) samples.push(top);
        if (top > 2 && top < start - 2) finish(true);
      };
      const onHome = (event) => {
        if (!event.isTrusted || event.key !== "Home" || deadline) return;
        window.homeMotion.armed = true;
        deadline = performance.now() + 5000;
        window.removeEventListener("keydown", onHome, true);
        timer = setTimeout(() => finish(), 5000);
      };
      window.homeMotion = { result, armed: false, stop: finish };
      window.addEventListener("keydown", onHome, { capture: true, passive: true });
      box.addEventListener("scroll", onScroll, { passive: true });
    }, startTop);
    try {
      await scrollPage.keyboard.press("Home");
      assert.equal(
        await scrollPage.evaluate(() => window.homeMotion.armed),
        true,
        "the motion budget starts at trusted Home",
      );
      const pageTab = scrollPage.getByRole("tab", { name: "Page", exact: true });
      await pageTab.waitFor({ state: "visible" });
      // Scope to the workspace tabs: a Today widget with several views has a tablist of its own.
      await scrollPage.waitForFunction(
        () =>
          [...document.querySelectorAll('[role="tab"][aria-selected="true"]')].some(
            (tab) => tab.textContent === "Page",
          ),
        null,
        { timeout: 5000 },
      );
      assert.ok(
        await pageTab.evaluate((element) => element === document.activeElement),
        "Page tab keeps keyboard focus",
      );
      const motion = await scrollPage.evaluate(() => window.homeMotion.result);
      assert.equal(motion.intermediate, true, "Home must produce a native intermediate scroll position within 5000ms");
      await atPage();
      assert.equal((await lastScroll()).behavior, "smooth", "Page scrolls smoothly to the top");
    } finally {
      await scrollPage.evaluate(() => window.homeMotion.stop());
    }
    await scrollPage.getByRole("button", { name: "Chat with your Heinzelmännchen" }).tap();
    await atPanel("chat");
    await toPage(scrollPage);
    await atPage();
    await scrollPage.getByRole("button", { name: "Chat with your Heinzelmännchen" }).tap();
    await atPanel("chat");
    await backToPage(scrollPage).tap();
    await atPage();
    await openTerminal(scrollPage);
    await atPanel("terminal");
    assert.equal((await lastScroll()).behavior, "smooth", "terminal header scrolls smoothly");
    await workspaceScroll.evaluate((element) => {
      element.scrollTop = 0;
    });
    await pressHeaderAction(scrollPage, "Show terminal");
    await atPanel("terminal");
    // A later selection cancels the pending Page transition, even after its fallback timer.
    await scrollPage.evaluate(() => {
      window.workspaceTimers = { started: [], cleared: [] };
    });
    await scrollPage.getByRole("tab", { name: "Page", exact: true }).tap();
    await scrollPage.waitForFunction(() => window.workspaceTimers.started.length > 0);
    await scrollPage.getByRole("button", { name: "Chat with your Heinzelmännchen" }).tap();
    await atPanel("chat");
    const timers = await scrollPage.evaluate(() => window.workspaceTimers);
    assert.ok(
      timers.started.length > 0 && timers.cleared.includes(timers.started.at(-1)),
      "superseded Page timer is cancelled",
    );
    assert.equal(await scrollPage.locator('[data-placement="below"]').getAttribute("data-active"), "chat");
    await scrollPage.emulateMedia({ reducedMotion: "reduce" });
    await backToPage(scrollPage).tap();
    await atPage();
    assert.equal((await lastScroll()).behavior, "instant", "back from the chat jumps, without animation");
    await openTerminal(scrollPage);
    await atPanel("terminal");
    assert.equal((await lastScroll()).behavior, "auto", "reduced motion also applies to panel navigation");
    await scrollPage.getByRole("tab", { name: "Page", exact: true }).tap();
    await atPage();
    assert.equal((await lastScroll()).behavior, "auto", "reduced motion avoids animation");
    await openTerminal(scrollPage);
    await atPanel("terminal");
    await scrollPage.emulateMedia({ reducedMotion: "no-preference" });
    await scrollPage.evaluate(() => {
      window.workspaceTimers = { started: [], cleared: [] };
    });
    await scrollPage.getByRole("tab", { name: "Page", exact: true }).tap();
    await scrollPage.waitForFunction(() => window.workspaceTimers.started.length > 0);
    await openNavigation(scrollPage);
    await scrollPage
      .locator("dialog.mobile-navigation")
      .getByRole("link", { name: "Heinzelmännchen", exact: true })
      .tap();
    await scrollPage.waitForURL("**/heinzel");
    await scrollPage.waitForFunction(() =>
      window.workspaceTimers.cleared.includes(window.workspaceTimers.started.at(-1)),
    );
    const routeTimers = await scrollPage.evaluate(() => window.workspaceTimers);
    assert.ok(routeTimers.cleared.includes(routeTimers.started.at(-1)), "route changes cancel the Page timer");
    await pressHeaderAction(scrollPage, "Specimen");
    await atPanel("specimen:inspector");
    await scrollPage.evaluate(() => {
      window.workspaceTimers = { started: [], cleared: [] };
    });
    await scrollPage.getByRole("tab", { name: "Page", exact: true }).tap();
    await scrollPage.waitForFunction(() => window.workspaceTimers.started.length > 0);
    await scrollPage.setViewportSize({ width: 1400, height: 900 });
    await scrollPage.waitForFunction(() => document.querySelector('[data-placement="beside"]'));
    await scrollPage.waitForFunction(() =>
      window.workspaceTimers.cleared.includes(window.workspaceTimers.started.at(-1)),
    );
    const resizeTimers = await scrollPage.evaluate(() => window.workspaceTimers);
    assert.ok(resizeTimers.cleared.includes(resizeTimers.started.at(-1)), "wide layout cancels the Page timer");
    await scrollPage.setViewportSize({ width: 390, height: 844 });
    await scrollPage.goto(url);
    await scrollPage.getByRole("heading", { name: "Today" }).waitFor();
    await scrollPage.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
    await openTerminal(scrollPage);
    await atPanel("terminal");
    const terminal = scrollPage.getByRole("region", { name: "Terminal", exact: true });
    const terminalKeys = terminal.getByRole("group", { name: "Terminal keys", exact: true });
    await assertContained(scrollPage, terminalKeys, "phone: terminal key row");
    for (const name of [
      "Escape",
      "Tab",
      "Control+C",
      "Control+Z",
      "Control+D",
      "Arrow left",
      "Arrow down",
      "Arrow up",
      "Arrow right",
    ]) {
      const key = terminalKeys.getByRole("button", { name, exact: true });
      await assertTouchTarget(key, `terminal ${name} key`, "phone");
    }
    const rightArrow = terminalKeys.getByRole("button", { name: "Arrow right", exact: true });
    await rightArrow.scrollIntoViewIfNeeded();
    await assertContained(scrollPage, rightArrow, "phone: horizontally scrolled terminal key");
    await scrollPage.screenshot({ path: join(shots, "mobile-terminal-keys.png") });
    const shellInput = terminal.locator(".xterm-helper-textarea");
    await scrollPage.waitForFunction(() => document.querySelector(".xterm-rows")?.textContent?.trim(), null, {
      timeout: 10_000,
    });
    // One program says it is ready and then waits: with two, Ctrl+C can fall between them and the second one lives on.
    await shellInput.pressSequentially("sh -c \"printf 'READY_%s\\n' ok; exec sleep 30\"");
    await shellInput.press("Enter");
    await scrollPage.waitForFunction(
      () => document.querySelector(".xterm-rows")?.textContent?.includes("READY_ok"),
      null,
      {
        timeout: 10_000,
      },
    );
    await terminalKeys.getByRole("button", { name: "Control+C", exact: true }).tap();
    await scrollPage.waitForFunction(() => document.querySelector(".xterm-rows")?.textContent?.includes("^C"), null, {
      timeout: 10_000,
    });
    await shellInput.pressSequentially("printf 'KEYS_TEST_%s\\n' ok");
    await shellInput.press("Enter");
    await scrollPage.waitForFunction(
      () => document.querySelector(".xterm-rows")?.textContent?.includes("KEYS_TEST_ok"),
      null,
      {
        timeout: 10_000,
      },
    );
    await scrollPage.setViewportSize({ width: 844, height: 320 });
    await pressHeaderAction(scrollPage, "Show terminal");
    await atPanel("terminal");
    // Bead f87: on hosted macOS this row stayed invisible for the whole wait, once in 13 main runs. The same wait now
    // says why: what hides the row (display, an inactive or hidden tab, a zero box) and which media rules apply.
    await terminalKeys.waitFor({ state: "visible" }).catch(async (error) => {
      const state = await scrollPage.evaluate(() => {
        const rows = [...document.querySelectorAll('fieldset[aria-label="Terminal keys"]')];
        return {
          viewport: [innerWidth, innerHeight],
          pointerFine: matchMedia("(pointer: fine)").matches,
          regions: document.querySelectorAll('section[aria-label="Terminal"], [role="region"][aria-label="Terminal"]')
            .length,
          rows: rows.map((row) => {
            const box = row.getBoundingClientRect();
            const view = row.parentElement;
            return {
              display: getComputedStyle(row).display,
              box: [Math.round(box.width), Math.round(box.height)],
              tabHidden: view?.getAttribute("aria-hidden") === "true",
              insideHidden: Boolean(row.closest("[hidden]")),
              tabBox: Math.round(view?.getBoundingClientRect().height ?? -1),
            };
          }),
        };
      });
      throw new Error(`${error.message}\nTerminal keys state: ${JSON.stringify(state)}`);
    });
    const landscapeEscape = terminalKeys.getByRole("button", { name: "Escape", exact: true });
    await landscapeEscape.scrollIntoViewIfNeeded();
    await assertTouchTarget(landscapeEscape, "landscape Escape key", "phone");
    await scrollPage.screenshot({ path: join(shots, "mobile-terminal-keys-landscape.png") });
    await scrollPage.getByRole("tab", { name: "Page", exact: true }).tap();
    await atPage();
    assert.equal((await lastScroll()).behavior, "smooth", "short landscape Page scrolls smoothly");
    await scrollPage.setViewportSize({ width: 390, height: 844 });
    // Doctor's process activity loads on its own and can arrive after the header action scrolled to the panel; it grows
    // the page above the panel by a screen or more. Hold it until that scroll started, so the panel must follow.
    let releaseActivity;
    const activityHeld = new Promise((resolve) => (releaseActivity = resolve));
    await scrollPage.route("**/api/system/doctor/activity**", async (route) => {
      await activityHeld;
      await route.continue();
    });
    await scrollPage.goto(`${new URL("/doctor?view=probe", url).href}${new URL(url).hash}`);
    await scrollPage.locator("main table").waitFor();
    const scrollsBefore = await scrollPage.evaluate(() => window.workspaceScrollCalls.length);
    await pressHeaderAction(scrollPage, "Specimen");
    await scrollPage.waitForFunction((count) => window.workspaceScrollCalls.length > count, scrollsBefore);
    releaseActivity();
    // Its window switch shows only once the report arrived.
    await scrollPage.locator("[data-process-activity] fieldset").waitFor({ state: "attached" });
    await atPanel("specimen:inspector");
    assert.equal(new URL(scrollPage.url()).pathname, "/doctor", "panel keeps the current page");
    assert.equal(new URL(scrollPage.url()).searchParams.get("view"), "probe");
    await scrollPage.getByRole("tab", { name: "Page", exact: true }).tap();
    await atPage();
    assert.equal(new URL(scrollPage.url()).pathname, "/doctor", "Page returns to the original route");
    await scrollPage.screenshot({ path: join(shots, "mobile-workspace-navigation.png") });
    await scrollPage.unrouteAll({ behavior: "wait" });
    await scrollPage.close();

    // The full sidebar retains its dock slot at a phone-sized width. Check the player itself and its controls fit and
    // remain actionable after a touch gesture; this says nothing about physical iOS Safari behavior.
    const soundPage = await browser.newPage({
      serviceWorkers: "block",
      userAgent:
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1",
      viewport: { width: 430, height: 932 },
      screen: { width: 430, height: 932 },
      isMobile: true,
      hasTouch: true,
      deviceScaleFactor: 2,
    });
    stage("phone-sound");
    await soundPage
      .context()
      .addCookies([
        { name: "hz_test", value: "signed", url: "https://www.youtube.com/", secure: true, sameSite: "None" },
      ]);
    await soundPage
      .context()
      .route("https://www.youtube.com/watch**", (route) =>
        route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Watch fixture</title>" }),
      );
    await soundPage.route("https://www.youtube.com/embed/**", (route) =>
      route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Account player fixture</title>" }),
    );
    const sound = {
      name: "mobile-dock-probe",
      title: "Mobile dock probe",
      kind: "stream",
      stream: {
        provider: "youtube",
        video: "tRsQsTMvPNg",
        frame_origin: "https://www.youtube-nocookie.com",
        embed_url: "https://www.youtube-nocookie.com/embed/tRsQsTMvPNg",
        watch_url: "https://www.youtube.com/watch?v=tRsQsTMvPNg",
      },
      module: null,
      plugin: null,
      selected: true,
      effective: true,
      fade_seconds: 0,
    };
    await soundPage.route("**/api/system/sound/list", (route) =>
      route.fulfill({
        json: {
          selected: sound.name,
          effective: sound.name,
          soundscapes: [sound],
          signals: {},
          volume: 50,
          follow_theme: false,
          mute_in_meetings: false,
          duck_while_typing: false,
        },
      }),
    );
    await soundPage.route("https://www.youtube-nocookie.com/embed/**", (route) =>
      route.fulfill({
        contentType: "text/html",
        body: `<!doctype html><html><body style="margin:0"><video muted autoplay playsinline></video><script>const c=document.createElement('canvas');c.width=320;c.height=180;const x=c.getContext('2d');setInterval(()=>{x.fillStyle='#308090';x.fillRect(0,0,320,180)},40);const v=document.querySelector('video');v.srcObject=c.captureStream(25);v.play();</script></body></html>`,
      }),
    );
    await watchMedia(soundPage);
    await soundPage.goto(url);
    await soundPage.getByRole("heading", { name: "Today" }).waitFor();
    await soundPage.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
    await openNavigation(soundPage);
    await soundPage.getByRole("button", { name: "Choose a soundscape", exact: true }).click();
    const soundDialog = soundPage.getByRole("dialog", { name: "Sound" });
    await soundDialog.getByText("Use your iPhone or iPad volume buttons to adjust YouTube audio.").waitFor();
    // Safari's toolbars and keyboard resize the window at the same width: the navigation and this dialog stay open.
    await soundPage.evaluate(() => window.dispatchEvent(new Event("resize")));
    await soundPage.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve))));
    assert.equal(await soundDialog.count(), 1, "a same-width resize keeps the sound dialog open");
    assert.equal(await soundDialog.getByRole("slider", { name: "Volume" }).count(), 0);
    assert.equal(await soundDialog.getByRole("switch", { name: "Softer while I type" }).count(), 0);
    await assertContained(soundPage, soundDialog, "iPhone sound controls");
    await soundPage.screenshot({ path: join(shots, "mobile-iphone-sound-controls.png") });
    await soundPage
      .getByRole("dialog", { name: "Sound" })
      .getByRole("button", { name: "Play Mobile dock probe", exact: true })
      .click();
    await soundPage.keyboard.press("Escape");
    await openNavigation(soundPage); // Escape may have closed the drawer with the picker; the player is docked in it
    const player = soundPage.getByRole("region", { name: "Mobile dock probe player" });
    await player.waitFor();
    const privateFrame = await (await player.locator("iframe").elementHandle()).contentFrame();
    try {
      await privateFrame.waitForURL(/youtube-nocookie\.com\/embed\//);
    } catch (error) {
      await reportMediaFailure(soundPage, "mobile private frame");
      throw error;
    }
    assert.equal(await privateFrame.evaluate(() => document.cookie.includes("hz_test=signed")), false);
    const playerFrameBox = await player.locator("iframe").boundingBox();
    assert.ok(playerFrameBox.width >= 200 && playerFrameBox.height >= 200, "YouTube's minimum player size");
    assert.equal(
      await player.getAttribute("data-dock"),
      "docked",
      "wide-portrait: stream player should be docked in the sidebar",
    );
    const playerBox = await player.boundingBox();
    const popOut = soundPage.getByRole("button", { name: "Pop the player out of the sidebar" });
    const popOutBox = await assertTouchTarget(popOut, "docked player pop-out control", "wide-portrait");
    assert.ok(
      playerBox &&
        playerBox.x >= 0 &&
        playerBox.y >= 0 &&
        playerBox.x + playerBox.width <= 430 + 1 &&
        playerBox.y + playerBox.height <= 932 + 1,
      `wide-portrait: docked player must fit viewport: ${JSON.stringify(playerBox)}`,
    );
    await closeNavigation(soundPage);
    assert.equal(await player.isVisible(), false, "a closed drawer takes its docked player along: the page is free");
    await soundPage.getByRole("button", { name: "Pause Mobile dock probe", exact: true }).tap();
    await soundPage.getByRole("button", { name: "Play Mobile dock probe", exact: true }).tap();
    await soundPage.screenshot({ path: join(shots, "mobile-compact-sound.png") });
    await openNavigation(soundPage);
    await player.waitFor();
    await popOut.tap();
    await soundPage.waitForFunction(() => document.querySelector('[data-dock="floating"]'));
    await soundPage.setViewportSize({ width: 360, height: 400 });
    await assertContained(soundPage, player, "rotated floating player");
    const playbackHelp = player.getByRole("button", { name: /Playback or sign-in trouble\?/ });
    await assertTouchTarget(playbackHelp, "playback help button", "short-landscape");
    await playbackHelp.tap();
    await assertContained(soundPage, player, "expanded playback recovery");
    const recoveryPane = soundPage.getByRole("region", { name: /Playback or sign-in trouble\?/ });
    await assertContained(soundPage, recoveryPane, "playback recovery popover");
    const accountChoice = recoveryPane.getByRole("button", { name: "Use YouTube sign-in" });
    await assertTouchTarget(accountChoice, "YouTube account player choice", "short-landscape");
    await accountChoice.tap();
    // The tap can return before the page has shown the other player: wait for that frame, never look once.
    await player
      .locator('iframe[src^="https://www.youtube.com/embed/"]')
      .waitFor({ timeout: 10_000 })
      .catch((error) => {
        throw new Error("explicit sign-in choice must switch to the regular YouTube origin", { cause: error });
      });
    const accountContent = await (await player.locator("iframe").elementHandle()).contentFrame();
    await accountContent.waitForURL(/youtube\.com\/embed\//);
    if (!useWebKit) {
      assert.equal(
        await accountContent.evaluate(() => document.cookie.includes("hz_test=signed")),
        true,
        "the regular player can receive the browser's YouTube session when third-party cookies are allowed",
      );
    }
    await playbackHelp.tap();
    const accountFrame = await player.locator("iframe").elementHandle();
    await recoveryPane.getByRole("button", { name: "Retry player" }).tap();
    assert.equal(await accountFrame.evaluate((frame) => frame.isConnected), false, "retry must replace the frame");
    await playbackHelp.tap();
    await recoveryPane.getByRole("button", { name: "Use private player" }).tap();
    await player
      .locator('iframe[src^="https://www.youtube-nocookie.com/embed/"]')
      .waitFor({ timeout: 10_000 })
      .catch((error) => {
        throw new Error("private player choice must restore the privacy-enhanced origin", { cause: error });
      });
    // The private-player switch remounts Help. Open it, then tap Help again before using the header link.
    await playbackHelp.tap();
    await recoveryPane.waitFor();
    await player.getByRole("button", { name: /Playback or sign-in trouble\?/, expanded: true }).waitFor();
    await playbackHelp.tap();
    await player.getByRole("button", { name: /Playback or sign-in trouble\?/, expanded: false }).waitFor();
    const openYouTube = player.getByRole("link", { name: "Open on YouTube" });
    await assertTouchTarget(openYouTube, "Open on YouTube", "short-landscape");
    const [youtubePage] = await Promise.all([soundPage.waitForEvent("popup"), openYouTube.tap()]);
    await youtubePage.waitForURL("https://www.youtube.com/watch**");
    assert.equal(new URL(youtubePage.url()).searchParams.get("v"), sound.stream.video);
    await player.waitFor({ state: "detached" });
    await youtubePage.close();
    result.dockedPlayer = {
      viewport: { width: 430, height: 932 },
      dockedBox: playerBox,
      popOutTarget: popOutBox,
      popOutUsable: true,
    };
    stage("phone-notifications");
    // A phone tests this device, even when a Mac backend reports its own notification failures.
    await soundPage.setViewportSize({ width: 390, height: 844 });
    await closeNavigation(soundPage);
    const testNotice = {
      id: "20261028T190000Z-iphone",
      kind: "test",
      title: "Notifications work",
      body: "A test on this device.",
      route: "/notifications",
      command: "hz system notify list",
      key: "test:iphone",
      urgent: true,
      at: "2026-10-28T19:00:00Z",
      due: "2026-10-28T19:00:00Z",
      popup: true,
      held: null,
      delivered_by: null,
      delivered_at: null,
    };
    await soundPage.route("**/api/system/notify/list**", (route) =>
      route.fulfill({ json: { notices: [testNotice], waiting: 1, native: "through Heinzel Notifier on macOS" } }),
    );
    await soundPage.route("**/api/system/notify/test**", (route) => {
      assert.equal(new URL(route.request().url()).searchParams.get("native"), "false");
      return route.fulfill({
        status: 503,
        json: {
          notice: testNotice,
          native: "macOS doesn't allow Heinzel Notifier",
          channels: [
            { name: "web", state: "closed", detail: "no web app is open" },
            { name: "native", state: "blocked", detail: "macOS doesn't allow Heinzel Notifier", fix: "open-settings" },
          ],
          pops_up: false,
        },
      });
    });
    await soundPage.getByRole("button", { name: /^Notifications(,|$)/ }).tap();
    const notifications = soundPage.getByRole("region", { name: "Notifications", exact: true });
    await notifications.getByRole("button", { name: "Send a test notification" }).tap();
    const report = notifications.getByRole("region", { name: "How the test went" });
    await report.getByText("The test was added to Notifications in this app.").waitFor();
    await report.getByText(/Add to Home Screen/).waitFor();
    await notifications.getByText("Saved in Notifications").waitFor();
    assert.doesNotMatch((await notifications.textContent()) ?? "", /macOS|Native pop-ups|no web app is open/);
    await assertContained(soundPage, notifications, "iPhone notification panel");
    await report.scrollIntoViewIfNeeded();
    await assertContained(soundPage, report, "iPhone notification test result");
    await soundPage.screenshot({ path: join(shots, "mobile-iphone-notification-test.png") });
    result.iphoneControls = { deviceVolume: true, notificationTest: true, serverActionsHidden: true };
    await soundPage.close();
    stage("phone-topbar");
    // The narrowest phones with the audio visualizer on (its default): the header keeps "Today" whole, and the
    // hidden-widgets count stays clear of the header's mascot, which reaches below the header line.
    // One width after the other on purpose: each page loads the whole app, and the gate runs this beside other lanes.
    for (const width of [360, 375]) {
      const topPage = await browser.newPage({
        viewport: { width, height: 812 },
        isMobile: true,
        hasTouch: true,
        serviceWorkers: "block",
      });
      await topPage.addInitScript(() =>
        localStorage.setItem("hz.onboarding", JSON.stringify({ step: "you", visited: [], closed: true })),
      );
      await topPage.route("**/api/system/ui/list", async (route) => {
        const response = await fetchOnce(route);
        const listing = await response.json();
        listing.push({
          id: "probe:hidden",
          module: "probe",
          kind: "widget",
          title: "Hidden probe",
          slots: { today: false },
          defaults: { today: true },
        });
        await route.fulfill({ response, json: listing });
      });
      await topPage.goto(url);
      await topPage.getByRole("heading", { name: "Today" }).waitFor();
      await topPage.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
      // A narrow screen gives the visualizer no column (8h41): it is a button in the top bar.
      const audio = topPage.locator(".workspace-topbar").getByRole("button", { name: /^Audio visualizer/ });
      await audio.waitFor();
      await topPage.getByRole("button", { name: /^Hidden widgets/ }).waitFor();
      const top = await topPage.evaluate(() => {
        const title = document.querySelector('.workspace-topbar button[aria-haspopup="menu"] > span');
        // The whole figure: the avatar draws its body outside the head's box.
        const figure = [
          ...(document
            .querySelector('.workspace-topbar [data-testid="chat-open-dot"]')
            ?.parentElement?.querySelectorAll("svg, svg *") ?? []),
        ]
          .map((part) => part.getBoundingClientRect())
          .filter((box) => box.width > 0 && box.height > 0);
        const mascot = figure.length
          ? new DOMRect(
              Math.min(...figure.map((box) => box.left)),
              Math.min(...figure.map((box) => box.top)),
              Math.max(...figure.map((box) => box.right)) - Math.min(...figure.map((box) => box.left)),
              Math.max(...figure.map((box) => box.bottom)) - Math.min(...figure.map((box) => box.top)),
            )
          : undefined;
        const count = document
          .querySelector('button[aria-label^="Hidden widgets"]')
          ?.parentElement?.querySelector(":scope > span[aria-hidden]")
          ?.getBoundingClientRect();
        return {
          title: title?.textContent,
          titleFits: !!title && title.scrollWidth <= title.clientWidth,
          // Touching counts too: the count must keep 4 px clear of the figure.
          overlap:
            !!mascot &&
            !!count &&
            count.left < mascot.right + 4 &&
            mascot.left - 4 < count.right &&
            count.top < mascot.bottom + 4 &&
            mascot.top - 4 < count.bottom,
          mascot: mascot?.toJSON(),
          count: count?.toJSON(),
        };
      });
      await topPage.screenshot({ path: join(shots, `mobile-topbar-${width}.png`) });
      assert.equal(top.title, "Today", JSON.stringify(top));
      assert.ok(top.titleFits, `${width}px: the header title is cut: ${JSON.stringify(top)}`);
      // A selector that stops matching must fail here, not pass the overlap check below for want of a box.
      assert.ok(
        top.mascot && top.count,
        `${width}px: mascot or hidden-widgets count not found: ${JSON.stringify(top)}`,
      );
      assert.equal(
        top.overlap,
        false,
        `${width}px: the hidden-widgets count touches the mascot: ${JSON.stringify(top)}`,
      );
      const target = await audio.boundingBox();
      assert.ok(
        target && target.width >= 44 && target.height >= 44 && target.x >= 0 && target.x + target.width <= width,
        `${width}px: the audio visualizer is not a touchable target on screen: ${JSON.stringify(target)}`,
      );
      await audio.tap();
      const controls = topPage.getByRole("region", { name: "Audio visualizer controls" });
      await controls.waitFor();
      await assertContained(topPage, controls, `${width}px audio visualizer controls`);
      await topPage.screenshot({ path: join(shots, `mobile-topbar-audio-${width}.png`) });
      await topPage.close();
    }
    result.topbar = { titleWhole: true, countClearOfMascot: true, audioReachable: true };
  }
} catch (error) {
  stage("failure-diagnostics");
  for (const context of browser.contexts())
    for (const page of context.pages()) {
      await page.screenshot({ path: join(shots, "mobile-failure.png") }).catch(() => {});
      const geometry = await page.evaluate(() =>
        [...document.querySelectorAll(".viewport-popover,[data-footer-content] button")].map((element) => ({
          label: element.getAttribute("aria-label"),
          id: element.id,
          bounds: element.getBoundingClientRect().toJSON(),
          style: element.getAttribute("style"),
        })),
      );
      writeFileSync(join(shots, "mobile-failure.json"), JSON.stringify(geometry, null, 2));
    }
  throw error;
} finally {
  stage("browser-cleanup");
  for (const context of browser.contexts())
    for (const page of context.pages()) await page.unrouteAll({ behavior: "ignoreErrors" }).catch(() => {});
  await browser.close();
}
stage("complete");
writeFileSync(join(shots, "mobile-responsive.json"), `${JSON.stringify(result, null, 2)}\n`);
console.log(JSON.stringify(result));
