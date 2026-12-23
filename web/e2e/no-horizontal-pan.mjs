// Phone viewports must never pan sideways: neither the document nor a vertical scroller may scroll horizontally.
// Mobile/touch emulation in Chromium; not physical iPhone Safari.
// Usage: node e2e/no-horizontal-pan.mjs URL SCREENSHOT_DIR
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { openTerminal } from "./open-navigation.mjs";

const [url, shots] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
const viewports = [
  { name: "iphone-375", width: 375, height: 812 },
  { name: "iphone-390", width: 390, height: 844 },
];
const wideBundle = `/plugin-assets/specimen/${"b".repeat(64)}/index.js`;

// A contributed page panel shaped like a forecast: a header with icon actions, a wide grid and a long word.
async function contributeForecast(page) {
  await page.route("**/api/system/ui/views**", (route) =>
    route.fulfill({
      json: [
        {
          id: "specimen:forecast",
          module: "specimen",
          plugin: "heinzel-unforeseen",
          title: "Forecast",
          fallback: "Forecast is unavailable",
          slot: "panel",
          order: 500,
          refresh: 60,
          abi: 1,
          section: null,
          route: null,
          bundle: wideBundle,
          styles: [],
          actions: {},
          source: null,
          problem: null,
        },
      ],
    }),
  );
  await page.route(`**${wideBundle}`, (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: `
    export default sdk => function Forecast({onClose}) {
      const e=sdk.React.createElement;
      return e("section",{"aria-label":"Forecast"},
        e("header",{style:{display:"flex",justifyContent:"space-between",padding:12}},
          e("h2",null,"FORECAST"),e(sdk.Button,{onClick:onClose,"aria-label":"Close Forecast"},"Close")),
        e("p",null,"Times are shown in the forecast location's time zone, which may differ from your time zone."),
        e("div",{style:{display:"grid",gridTemplateColumns:"repeat(2,minmax(9rem,1fr))",gap:16,padding:16}},
          ...["Wind","Humidity","Chance of rain","Rain, next 24 h"].map(label=>e("div",{key:label},label))),
        e("div",{style:{overflowX:"auto"}},e("table",null,e("tbody",null,e("tr",null,
          ...Array.from({length:24},(_,h)=>e("td",{key:h,style:{padding:"0 12px"}},String(h).padStart(2,"0")+":00")))))));
    }`,
    }),
  );
}

async function ready(page) {
  await page.locator("#splash").waitFor({ state: "hidden" });
  await page.waitForFunction(() => !document.getElementById("root")?.hasAttribute("inert"));
  await page.waitForTimeout(400);
}

// Facts after trying to pan every vertical scroller and the page sideways, as a touch pan would.
function panFacts() {
  const intended = (element) =>
    element.closest(
      "pre, table, .xterm, .hz-ticker, [role=tablist], [class*='overflow-x-auto'], [class*='overflow-auto'], [style*='overflow-x']",
    );
  const panned = [];
  const scrollers = [document.scrollingElement, ...document.querySelectorAll("body *")].filter((element) => {
    if (!element || element.closest("[hidden], [aria-hidden=true]")) return false;
    const style = getComputedStyle(element);
    // Horizontal scrollers, and vertical ones: their x axis can be hidden, yet still scrolled by focus or script.
    return element === document.scrollingElement || /(auto|scroll)/.test(style.overflowX + style.overflowY);
  });
  for (const element of scrollers) {
    if (element !== document.scrollingElement && intended(element)) continue;
    const edge = element.getBoundingClientRect().right + 1;
    // Named before the pan moves them: the children that make this scroller wider than itself.
    const wide = [...element.querySelectorAll("*")]
      .filter((child) => !intended(child.parentElement) && child.getBoundingClientRect().right > edge)
      .slice(0, 8)
      .map((child) => `${child.tagName.toLowerCase()}.${String(child.className).slice(0, 90)}`);
    element.scrollLeft = 10_000;
    if (element.scrollLeft > 0)
      panned.push({
        element: `${element.tagName.toLowerCase()}.${String(element.className).slice(0, 90)}`,
        scrollLeft: element.scrollLeft,
        scrollWidth: element.scrollWidth,
        clientWidth: element.clientWidth,
        wide,
      });
    element.scrollLeft = 0;
  }
  // Elements whose box reaches past the right viewport edge, unless an overflow-x container inside the viewport
  // scrolls or clips them.
  const contained = (element) => {
    for (let parent = element.parentElement; parent && parent !== document.body; parent = parent.parentElement)
      if (getComputedStyle(parent).overflowX !== "visible" && parent.getBoundingClientRect().right <= innerWidth + 1)
        return true;
    return false;
  };
  const beyond = [];
  for (const element of document.querySelectorAll("#root *")) {
    if (element.closest("[hidden], [aria-hidden=true], .sr-only")) continue;
    const box = element.getBoundingClientRect();
    if (box.width > 0 && box.height > 0 && box.right > innerWidth + 1 && !contained(element))
      beyond.push(`${element.tagName.toLowerCase()}.${String(element.className).slice(0, 90)} right=${box.right}`);
  }
  return {
    width: innerWidth,
    scrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    panned,
    beyond: beyond.slice(0, 12),
  };
}

const browser = await chromium.launch().catch(() => chromium.launch({ channel: "chrome" }));
const cases = [];
try {
  for (const viewport of viewports) {
    const context = await browser.newContext({
      viewport: { width: viewport.width, height: viewport.height },
      isMobile: true,
      hasTouch: true,
      deviceScaleFactor: 3,
      serviceWorkers: "block",
    });
    const page = await context.newPage();
    await contributeForecast(page);
    const visit = async (name, path, open) => {
      const target = new URL(url);
      const [pathname, search = ""] = path.split("?");
      target.pathname = pathname;
      target.search = search;
      await page.goto(target.href);
      await ready(page);
      if (open) await open();
      const facts = await page.evaluate(panFacts);
      cases.push({ viewport: viewport.name, page: name, ...facts });
      await page.screenshot({ path: join(shots, `no-pan-${viewport.name}-${name}.png`) });
      console.error(`NO_PAN:${JSON.stringify(cases.at(-1))}`);
    };
    await visit("today", "/");
    await visit("forecast", "/?panel=specimen:forecast", () =>
      page.getByRole("heading", { name: "FORECAST" }).waitFor(),
    );
    await visit("notifications", "/?panel=notifications");
    await visit("calendar", "/", async () => {
      await page.getByRole("button", { name: "Calendar" }).first().click();
      await page.waitForTimeout(400);
    });
    await visit("heinzels", "/heinzel", async () => {
      // The longest core title is said to its end on phones from 360 pixels on.
      const title = page.locator(".workspace-topbar .truncate").first();
      const cut = await title.evaluate((element) => element.scrollWidth - element.clientWidth);
      if (viewport.width >= 360) assert.ok(cut <= 0, `${viewport.name}: the page's title is cut by ${cut}px`);
    });
    await visit("workflow", "/contracts", async () => {
      const graph = await page.getByRole("region", { name: "Workflow graph" }).boundingBox();
      assert.ok(graph && graph.height > 300, `${viewport.name}: the workflow graph has no height`);
    });
    await visit("settings", "/?settings=hz", () => page.getByRole("searchbox", { name: "Filter settings" }).waitFor());
    await visit("terminal", "/", async () => {
      await openTerminal(page);
      await page.waitForTimeout(400);
    });
    await context.close();
  }
  // A phone in landscape: the workflow graph fills most of the view, and a swipe over it still scrolls the page to what
  // stands below. Real touches through the browser's own protocol, since a scripted scroll would prove nothing.
  {
    const context = await browser.newContext({
      viewport: { width: 844, height: 390 },
      isMobile: true,
      hasTouch: true,
      serviceWorkers: "block",
    });
    const page = await context.newPage();
    const target = new URL(url);
    target.pathname = "/contracts";
    await page.goto(target.href);
    await ready(page);
    const graph = page.getByRole("region", { name: "Workflow graph" });
    await graph.locator(".react-flow__node").first().waitFor();
    const touch = await context.newCDPSession(page);
    const swipe = async (from, to) => {
      const at = (share) => [{ x: from.x + (to.x - from.x) * share, y: from.y + (to.y - from.y) * share }];
      await touch.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: at(0) });
      for (let step = 1; step <= 10; step++) {
        await touch.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: at(step / 10) });
        await page.waitForTimeout(16);
      }
      await touch.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      await page.waitForTimeout(500);
    };
    const scrolled = () =>
      page.evaluate(() => {
        const box = [...document.querySelectorAll(".workspace-scroll, main")].find(
          (element) => element.scrollHeight > element.clientHeight + 40,
        );
        return box ? { top: box.scrollTop, end: box.scrollHeight - box.clientHeight } : null;
      });
    const before = await scrolled();
    assert.ok(before, "the page is taller than a phone in landscape");
    await graph.evaluate((element) => element.scrollIntoView({ block: "center" }));
    const start = await scrolled();
    const box = await graph.boundingBox();
    const middle = { x: box.x + box.width / 2, y: Math.min(330, box.y + box.height * 0.7) };
    for (let time = 0; time < 6; time++) await swipe(middle, { x: middle.x + 4, y: middle.y - 200 });
    const after = await scrolled();
    assert.ok(after.top > start.top, `a swipe over the graph scrolls the page: ${JSON.stringify({ start, after })}`);
    assert.ok(after.end - after.top <= 1, `the page's end is reachable by swipes: ${JSON.stringify(after)}`);
    await graph.evaluate((element) => element.scrollIntoView({ block: "center" }));
    const transform = () => page.locator(".react-flow__viewport").evaluate((element) => element.style.transform);
    const still = await transform();
    const again = await graph.boundingBox();
    const centre = { x: again.x + again.width / 2, y: again.y + again.height / 2 };
    await swipe(centre, { x: centre.x - 160, y: centre.y + 6 });
    assert.notEqual(await transform(), still, "a swipe sideways moves the graph");
    await page.screenshot({ path: join(shots, "workflow-landscape.png") });
    await context.close();
  }
} finally {
  await browser.close();
}
writeFileSync(join(shots, "no-horizontal-pan.json"), `${JSON.stringify(cases, null, 2)}\n`);
for (const facts of cases) {
  const where = `${facts.viewport} ${facts.page}`;
  assert.ok(facts.scrollWidth <= facts.width, `${where}: the page is ${facts.scrollWidth}px wide in ${facts.width}px`);
  assert.deepEqual(facts.panned, [], `${where}: a vertical scroller pans sideways`);
  assert.deepEqual(facts.beyond, [], `${where}: content reaches past the right edge`);
}
console.log(JSON.stringify({ cases: cases.map(({ viewport, page }) => ({ viewport, page })) }));
