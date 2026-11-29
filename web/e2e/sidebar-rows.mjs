// The sidebar's bookmark rows against a real `hz ui`: the same height, gap and touch target as the navigation's own
// rows (layout/navRows.ts), on desktop and in phone portrait and landscape, with axe on the navigation.
// Engine: PLAYWRIGHT_BROWSER=webkit, else Chromium. Usage: node e2e/sidebar-rows.mjs URL SCREENSHOT_DIR
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [url, shots] = process.argv.slice(2);
if (!url || !shots) throw new Error("Usage: node e2e/sidebar-rows.mjs URL SCREENSHOT_DIR");
mkdirSync(shots, { recursive: true });
const engineName = process.env.PLAYWRIGHT_BROWSER === "webkit" ? "webkit" : "chromium";
const browser = await (engineName === "webkit" ? webkit : chromium).launch({ headless: true });
const manager = `${new URL("/bookmarks", url).href}${new URL(url).hash}`;
const home = url;
const settled = (page) => page.locator("#splash").waitFor({ state: "hidden", timeout: 15_000 });
const VIEWPORTS = [
  { name: "desktop", viewport: { width: 1440, height: 900 }, touch: false },
  { name: "phone-portrait", viewport: { width: 390, height: 844 }, touch: true },
  { name: "phone-landscape", viewport: { width: 844, height: 390 }, touch: true },
];
const result = { engine: engineName, viewports: {} };

/** Heights of the rows and the gaps between neighbours, for the navigation's links and the bookmark tree. */
const measure = (page) =>
  page.evaluate(() => {
    const boxes = (elements) => elements.map((element) => element.getBoundingClientRect());
    const gaps = (list) => list.slice(1).map((box, index) => Math.round(box.top - list[index].bottom));
    const nav = document.querySelector('nav[aria-label="Main"]');
    // The first list of the navigation with several links in a row: the rows to compare with.
    const list = [...(nav?.querySelectorAll("ul") ?? [])].find(
      (ul) => ul.querySelectorAll(":scope > li > a").length > 1,
    );
    const links = boxes([...(list?.querySelectorAll(":scope > li > a") ?? [])].slice(0, 3));
    const rows = boxes([...document.querySelectorAll('[role="tree"][aria-label="Bookmarks"] [role="treeitem"]')]);
    return {
      link: links.map((box) => Math.round(box.height)),
      linkGaps: gaps(links),
      bookmark: rows.map((box) => Math.round(box.height)),
      bookmarkGaps: gaps(rows),
    };
  });

try {
  // Three bookmarks, added in the manager like a person would; their sites are reserved names hz never asks.
  const setup = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: "block" });
  const page = await setup.newPage();
  await page.goto(manager);
  await settled(page);
  const address = page.getByRole("textbox", { name: "Address of the new bookmark" });
  for (const site of ["https://example.com/", "https://example.org/", "https://docs.example/"]) {
    await address.fill(site);
    await page.getByRole("button", { name: "Add bookmark" }).click();
    await page.getByRole("list", { name: "Bookmarks and folders" }).getByText(new URL(site).host).first().waitFor();
  }
  await setup.close();

  for (const { name, viewport, touch } of VIEWPORTS) {
    const context = await browser.newContext({
      viewport,
      serviceWorkers: "block",
      ...(touch ? { hasTouch: true, isMobile: true } : {}),
    });
    const view = await context.newPage();
    await view.goto(home);
    await settled(view);
    const expand = view.getByRole("button", { name: "Expand navigation" });
    if (touch && (await expand.count())) await expand.first().tap();
    const tree = view.getByRole("tree", { name: "Bookmarks" });
    await tree.getByRole("treeitem").nth(2).waitFor();
    await tree.scrollIntoViewIfNeeded();
    const facts = await measure(view);
    assert.equal(facts.bookmark.length, 3, `${name}: three bookmark rows`);
    assert.ok(facts.link.length >= 2, `${name}: navigation rows to compare with`);
    const row = facts.link[0];
    for (const height of [...facts.link, ...facts.bookmark])
      assert.equal(height, row, `${name}: every row ${row}px high, got ${JSON.stringify(facts)}`);
    for (const gap of facts.bookmarkGaps)
      assert.equal(gap, facts.linkGaps[0], `${name}: bookmark gap as the navigation's, got ${JSON.stringify(facts)}`);
    assert.ok(row >= (touch ? 44 : 32), `${name}: a ${touch ? 44 : 32}px target, got ${row}`);
    await view.evaluate(axe);
    const report = await view.evaluate(() =>
      window.axe.run(document.querySelector('nav[aria-label="Main"]'), {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
      }),
    );
    assert.deepEqual(
      report.violations.map((item) => item.id),
      [],
      `${name}: accessibility`,
    );
    await view.screenshot({ path: join(shots, `sidebar-rows-${engineName}-${name}.png`) });
    result.viewports[name] = { row, gap: facts.linkGaps[0] };
    await context.close();
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
