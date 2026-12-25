// The small (i) that says where a card's numbers come from, in real Chromium and WebKit at 1600, 900 and 390 px, light
// and dark: on every kind of card in the same corner, left of Open and Hide, clear of the title, 44 px to press on a
// phone, and on no card that says nothing. A press opens the lines inside the screen (a phone: a sheet from below),
// the keyboard does too, Escape and a press beside close them; a footer pane stays open under them. No axe finding.
// Argument: optionally a directory for the pictures.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [shots] = process.argv.slice(2);
if (shots) mkdirSync(shots, { recursive: true });

const about = {
  where: "The shop's own order list, read through its API.",
  what: "Every paid order since midnight, refunds left out.",
  how: "The sum of the orders, each at the rate of its day.",
  missing: "Orders of the last ten minutes may not be there yet.",
  read_at: new Date(new Date().setHours(9, 30, 0, 0)).toISOString(),
};
const open = { kind: "navigate", path: "/settings" };
const series = [3, 5, 4, 8, 12].map((value, n) => ({ at: `${9 + n}:00`, value }));
const cards = {
  metric: [{ kind: "metric", label: "Orders today", value: "1,488", delta: "12 more than yesterday", about }, open],
  plain: [{ kind: "metric", label: "Books on the shelves", value: "240" }],
  progress: [{ kind: "progress", label: "Parcels packed", done: 7, total: 12, about }],
  card: [{ kind: "card", title: "Best day this week", body: "Thursday, 1,912 orders.", icon: "star", about }, open],
  list: [{ kind: "list", title: "Most wanted", items: [{ text: "Atlas" }, { text: "Cookbook" }], about }, open],
  chart: [{ kind: "chart", title: "Orders by hour", summary: "Rises from 3 to 12 by 13:00", series, about }, open],
  graphic: [{ kind: "graphic", label: "Returned", value: "2%", caption: "of all parcels this month", about }, open],
  picture: [
    {
      kind: "graphic",
      label: "Shop is open",
      value: "till 18:00",
      caption: "Main street",
      detail: "Every shop opens at nine in the morning; on Saturdays the one in Main street closes at two.",
      icon: "clock",
      about,
    },
  ],
  text: [
    { kind: "text", title: "Morning report", text: "Orders are **up**. Two parcels wait for a label.", about },
    open,
  ],
};
for (const [widget] of Object.values(cards)) widget.tone ??= "neutral";
for (const item of cards.list[0].items) item.tone = "neutral";
const entry = { module: "shop", plugin: "heinzel-shop", refresh: 900, problem: null };
const widgets = Object.entries(cards).map(([id, [widget, detail = null]], n) => ({
  ...entry,
  id: `shop:${id}`,
  order: 100 + n,
  slots: { today: true },
  widget,
  detail,
}));
const views = ["Today", "This week"].map((label, n) => ({
  id: `v${n}`,
  label,
  widget: {
    ...cards.metric[0],
    label: `Orders, ${label.toLowerCase()}`,
    about: { what: `Every paid order, ${label}.` },
  },
}));
widgets.push({ ...widgets[0], id: "shop:views", order: 200, widget: views[0].widget, views, selected: null });
const status = [
  {
    ...entry,
    id: "shop:footer",
    order: 100,
    slots: { footer: true, sidebar: false },
    item: {
      text: "12 orders to send",
      tone: "warn",
      icon: "inbox",
      detail: [{ text: "Oldest: 2 days", tone: "warn" }],
      about,
    },
  },
];
const SIZES = [
  ["1600", { width: 1600, height: 1000 }, false],
  ["900", { width: 900, height: 900 }, false],
  ["390", { width: 390, height: 844 }, true],
];
const MARKED = widgets.map((widget) => widget.id).filter((id) => id !== "shop:plain");

const server = await journeyServer("about-numbers");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const results = [];

/** Where a card's sign stands, and whether a finger at its edge still hits it. */
const measure = (card) =>
  card.evaluate((element) => {
    const shown = (all) => [...all].filter((one) => !one.closest("[inert]"));
    const [sign] = shown(element.querySelectorAll("[data-about-sign]"));
    const [title] = shown(element.querySelectorAll("h3"));
    const chrome = element.querySelector("[data-pane-chrome]").getBoundingClientRect();
    const box = sign.getBoundingClientRect();
    const words = document.createRange();
    words.selectNodeContents(title);
    const text = words.getBoundingClientRect();
    const hit = (x, y) => sign.contains(document.elementFromPoint(x, y));
    return {
      size: Math.min(box.width, box.height),
      gap: Math.round(chrome.left - box.right),
      level: Math.round(chrome.top + chrome.height / 2 - (box.top + box.height / 2)),
      clear: text.right <= box.left + 0.5 || text.bottom <= box.top || text.top >= box.bottom,
      hit: [
        hit(box.left + 2, box.top + box.height / 2),
        hit(box.left + box.width / 2, box.bottom - 2),
        hit(box.left + box.width / 2, box.top + 2),
      ],
      after: title.compareDocumentPosition(sign) & Node.DOCUMENT_POSITION_FOLLOWING,
    };
  });

try {
  for (const [engineName, engine] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const browser = await engine.launch();
    try {
      for (const [size, viewport, phone] of SIZES) {
        for (const mode of ["light", "dark"]) {
          const where = `${engineName} ${size} ${mode}`;
          const page = await browser.newPage({ viewport, isMobile: phone, hasTouch: phone });
          const errors = [];
          page.on("pageerror", (error) => errors.push(String(error)));
          const answers = {
            "/api/system/ui/widgets": widgets,
            "/api/system/ui/status": status,
            "/api/system/ui/list": [],
          };
          await page.route(
            (url) => url.pathname.startsWith("/api/"),
            (route) => {
              const path = new URL(route.request().url()).pathname;
              const item = new URL(route.request().url()).searchParams.get("item");
              const answer = answers[path];
              if (!answer) return route.fulfill({ status: 404, json: { error: "not in this fixture" } });
              return route.fulfill({ json: item ? answer.filter((one) => one.id === item) : answer });
            },
          );
          await page.goto(`http://127.0.0.1:${address.port}/e2e/about-numbers.html?mode=${mode}`);
          const card = (id) => page.locator(`[data-widget="${id}"]`);
          const lines = page.getByRole("dialog", { name: "About these numbers" });
          const press = (locator) => (phone ? locator.tap() : locator.click());
          const picture = (name) =>
            shots && page.screenshot({ path: `${shots}/${engineName}-${size}-${mode}-${name}.png` });
          await card("shop:views").waitFor();
          await page.evaluate(() => document.fonts.ready);

          assert.equal(
            await card("shop:plain").locator("[data-about-sign]").count(),
            0,
            `${where}: nothing said, no sign`,
          );
          for (const id of MARKED) {
            await card(id).scrollIntoViewIfNeeded();
            const at = await measure(card(id));
            assert.ok(at.size >= (phone ? 44 : 32), `${where} ${id}: ${at.size} px to press`);
            assert.ok(Math.abs(at.gap - 6) <= 1, `${where} ${id}: left of the corner's buttons (${at.gap})`);
            assert.ok(Math.abs(at.level) <= 1, `${where} ${id}: on their line (${at.level})`);
            assert.ok(at.clear, `${where} ${id}: clear of the title`);
            assert.deepEqual(at.hit, [true, true, true], `${where} ${id}: a press at its edge hits it`);
            assert.ok(at.after, `${where} ${id}: read after the title`);
          }
          const under = await card("shop:progress").evaluate(
            (element) =>
              element.querySelector("[role=progressbar], progress").getBoundingClientRect().top -
              element.querySelector("[data-about-sign]").getBoundingClientRect().bottom,
          );
          assert.ok(under >= 0, `${where}: the bar begins under the sign (${under})`);
          const beyond = await card("shop:picture").evaluate(
            (element) =>
              [...element.querySelectorAll("p")].at(-1).getBoundingClientRect().right -
              element.querySelector("[data-about-sign]").getBoundingClientRect().right,
          );
          assert.ok(beyond > 0, `${where}: only the label makes room for the sign, not the text under it (${beyond})`);
          await page.evaluate(() => window.scrollTo(0, 0));
          await picture("cards");

          // A press opens them on the screen, with the focus; Escape gives it back to the sign.
          const sign = card("shop:metric").getByRole("button", { name: "About these numbers" });
          await press(sign);
          await lines.waitFor();
          assert.equal(await lines.getByRole("term").count(), 5, `${where}: four lines and when`);
          const box = await lines.locator("dl").boundingBox();
          assert.ok(box.x >= 0 && box.x + box.width <= viewport.width, `${where}: inside the screen's width`);
          assert.ok(box.y >= 0 && box.y + box.height <= viewport.height, `${where}: inside the screen's height`);
          if (phone) assert.ok(box.y > viewport.height / 2, `${where}: a sheet from below`);
          assert.ok(
            await lines.evaluate((element) => element.contains(document.activeElement)),
            `${where}: the focus is in the lines`,
          );
          await page.evaluate(axe);
          const report = await page.evaluate(() =>
            window.axe.run(document, {
              runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
            }),
          );
          assert.deepEqual(
            report.violations.map((item) => `${item.id}: ${item.nodes.map((node) => node.target).join(", ")}`),
            [],
            `${where}: accessibility`,
          );
          await picture("open");
          await page.keyboard.press("Escape");
          await lines.waitFor({ state: "detached" });
          assert.ok(await sign.evaluate((element) => element === document.activeElement), `${where}: back on the sign`);

          // The keyboard alone.
          await page.keyboard.press("Enter");
          await lines.waitFor();
          // A press beside them.
          if (phone) await page.touchscreen.tap(viewport.width / 2, 40);
          else await page.mouse.click(4, viewport.height / 2);
          await lines.waitFor({ state: "detached" });

          if (!phone) {
            // A mouse that rests on the sign sees them without a press, and keeps them on the way into them.
            await sign.hover();
            await lines.waitFor();
            await lines.hover();
            await page.waitForTimeout(400);
            assert.equal(await lines.count(), 1, `${where}: the lines stay under the mouse`);
            await page.mouse.move(4, viewport.height / 2);
            await lines.waitFor({ state: "detached" });
          }

          // Each view of a card its own, and only the one showing can be pressed.
          const several = card("shop:views");
          await several.scrollIntoViewIfNeeded();
          await press(several.getByRole("button", { name: "About these numbers" }));
          assert.match(await lines.textContent(), /Every paid order, Today/, `${where}: the first view's own`);
          await page.keyboard.press("Escape");
          await press(several.getByRole("tab", { name: "This week" }));
          await page.waitForTimeout(700);
          await press(several.getByRole("button", { name: "About these numbers" }));
          assert.match(await lines.textContent(), /Every paid order, This week/, `${where}: the second view's own`);
          await page.keyboard.press("Escape");
          await lines.waitFor({ state: "detached" });

          // Beside a panel's tabs.
          const panel = page.getByRole("complementary", { name: "Shop" });
          await panel.scrollIntoViewIfNeeded();
          await press(panel.getByRole("button", { name: "About these numbers" }));
          assert.match(await lines.textContent(), /Books lent to friends/, `${where}: the panel's own`);
          await page.keyboard.press("Escape");
          await lines.waitFor({ state: "detached" });

          // In a footer pane, which stays under the lines.
          await press(page.getByRole("button", { name: /12 orders to send/ }));
          const pane = page.locator("[data-footer-pane]");
          await pane.waitFor();
          await press(pane.getByRole("button", { name: "About these numbers" }));
          await lines.waitFor();
          await lines.getByText("Where from").click();
          assert.equal(await pane.count(), 1, `${where}: the pane stays`);
          await picture("pane");
          await page.keyboard.press("Escape");
          await lines.waitFor({ state: "detached" });
          assert.equal(await pane.count(), 1, `${where}: Escape closes the lines first`);

          const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
          assert.ok(wide <= 0, `${where}: nothing wider than the screen`);
          assert.deepEqual(errors, [], `${where}: page errors`);
          results.push({ browser: engineName, width: size, mode });
          await page.close();
        }
      }
    } finally {
      await browser.close();
    }
  }
  console.log(JSON.stringify(results));
} finally {
  await server.close();
}
