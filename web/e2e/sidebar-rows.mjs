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

/**
 * The navigation lists its screens once hz said which mode it is in, and its contracts once hz listed them; the
 * bookmarks wait for neither answer. Wait for both before measuring the rows, or dragging rows that still move.
 */
const navigationListed = (view) =>
  view.waitForFunction(() => {
    const nav = document.querySelector('nav[aria-label="Main"]');
    const lists = [...(nav?.querySelectorAll("ul") ?? [])];
    return (
      nav?.querySelector('a[href="/heinzel"]') &&
      nav.querySelector('a[href^="/contracts/"]') &&
      lists.some((ul) => ul.querySelectorAll(":scope > li > a").length > 1)
    );
  });

/** The titles of the tree's rows, top to bottom. */
const order = (view) =>
  view
    .getByRole("tree", { name: "Bookmarks" })
    .getByRole("treeitem")
    .evaluateAll((items) => items.map((item) => item.textContent?.trim()));

/** The grip of a row and the row's box, once the row is in view. */
async function gripOf(view, title) {
  const row = view.getByRole("tree", { name: "Bookmarks" }).getByRole("treeitem", { name: title });
  await row.scrollIntoViewIfNeeded();
  const box = await row.boundingBox();
  return { grip: view.locator(`[data-bookmark-grip="${await row.getAttribute("data-bookmark")}"]`), box };
}

/**
 * Drag a row by its grip to the top edge of another: a mouse on desktop, the pointer events of a finger on a phone (the
 * engines have no scriptable touch drag), with `inProgress` called while the drop line is shown.
 */
async function dragBefore(view, touch, title, target, inProgress) {
  const from = await gripOf(view, title);
  const to = await gripOf(view, target);
  const startX = from.box.x + from.box.width - 16;
  const startY = from.box.y + from.box.height / 2;
  const endY = to.box.y + 4;
  const fire = (type, y) =>
    from.grip.evaluate(
      (grip, args) =>
        grip.dispatchEvent(
          new PointerEvent(args.type, {
            bubbles: true,
            pointerId: 7,
            pointerType: "touch",
            isPrimary: true,
            button: 0,
            clientX: args.x,
            clientY: args.y,
          }),
        ),
      { type, x: startX, y },
    );
  if (!touch) {
    await view.mouse.move(startX, startY);
    await view.mouse.down();
    await view.mouse.move(startX, (startY + endY) / 2, { steps: 4 });
    await view.mouse.move(startX, endY, { steps: 4 });
  } else {
    await fire("pointerdown", startY);
    await fire("pointermove", (startY + endY) / 2);
    await fire("pointermove", endY);
  }
  await view.locator("[data-drop]").first().waitFor({ state: "attached" });
  await inProgress();
  if (!touch) await view.mouse.up();
  else await fire("pointerup", endY);
}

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
    await navigationListed(view);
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

    // Reordering in place: Alt+Down moves the focused row and says so, a grip drag moves another, hz keeps both.
    assert.equal(await view.locator("[data-bookmark-grip]").count(), 3, `${name}: a grip on every row`);
    const first = await order(view);
    await tree.getByRole("treeitem").first().focus();
    await view.keyboard.press("Alt+ArrowDown");
    await view.getByText(/^Moved .* to position 2 of 3\.$/).waitFor({ state: "attached" });
    assert.deepEqual(await order(view), [first[1], first[0], first[2]], `${name}: Alt+Down moved the first row down`);
    assert.equal(
      await view.evaluate(() => document.activeElement?.textContent?.trim()),
      first[0],
      `${name}: focus kept`,
    );
    await view.keyboard.press("Alt+ArrowUp");
    await view.getByText(/^Moved .* to position 1 of 3\.$/).waitFor({ state: "attached" });
    assert.deepEqual(await order(view), first, `${name}: Alt+Up moved it back`);
    for (const scheme of ["light", "dark"]) {
      await view.emulateMedia({ colorScheme: scheme });
      const before = await order(view);
      const last = before[2];
      await dragBefore(view, touch, last, before[0], () =>
        view.screenshot({ path: join(shots, `sidebar-drag-${engineName}-${name}-${scheme}-in-progress.png`) }),
      );
      await view.getByText(/^Moved .* to position 1 of 3\.$/).waitFor({ state: "attached" });
      assert.deepEqual(await order(view), [last, before[0], before[1]], `${name} ${scheme}: dragged to the top`);
      await view.screenshot({ path: join(shots, `sidebar-drag-${engineName}-${name}-${scheme}-after.png`) });
    }
    const dragged = await order(view);
    await view.reload();
    await settled(view);
    if (touch && (await expand.count())) await expand.first().tap();
    await tree.getByRole("treeitem").nth(2).waitFor();
    await navigationListed(view);
    assert.deepEqual(await order(view), dragged, `${name}: hz kept the new order over a reload`);
    await view.evaluate(axe);
    const again = await view.evaluate(() =>
      window.axe.run(document.querySelector('nav[aria-label="Main"]'), {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
      }),
    );
    assert.deepEqual(
      again.violations.map((item) => item.id),
      [],
      `${name}: accessibility after reordering`,
    );
    result.viewports[name].reordered = true;
    await context.close();
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify(result));
