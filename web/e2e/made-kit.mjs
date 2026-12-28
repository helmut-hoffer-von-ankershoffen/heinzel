// The parts of a Heinzel's page (ADR 0244) in the page they run in, with its real policy: in Chromium and WebKit, on a
// phone and a desk, in every theme, light and dark. Looked at: nothing breaks or leaves the page's width, no two labels
// lie on each other, axe finds nothing, a finger finds every button, the keyboard reaches everything, a change of theme
// or of data keeps what the person did, and words from data stay words. HZ_KIT_PICTURES: a folder for pictures;
// HZ_KIT_ONLY: one engine; HZ_KIT_PAGES: a folder of pages (`*.html`, with `*.js` and `*.json` beside them) instead.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { basename, join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { DATA, PAGES, THEMES } from "./made-kit-pages.mjs";
import { defaults, look, shown, stand, themed } from "./made-kit-stand.mjs";

const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const pictures = process.env.HZ_KIT_PICTURES;
const only = process.env.HZ_KIT_ONLY;
const folder = process.env.HZ_KIT_PAGES;
if (pictures) mkdirSync(pictures, { recursive: true });
const beside = (name, end) => {
  const path = join(folder, name.replace(/\.html$/, end));
  return existsSync(path) ? readFileSync(path, "utf8") : undefined;
};
const pages = folder
  ? readdirSync(folder)
      .filter((name) => name.endsWith(".html"))
      .map((name) => ({
        name: basename(name, ".html"),
        html: readFileSync(join(folder, name), "utf8"),
        script: beside(name, ".js"),
        data: JSON.parse(beside(name, ".json") ?? "{}"),
      }))
  : Object.entries(PAGES).map(([name, html]) => ({ name, html, data: DATA }));
const LOOKS = [
  ["default", false],
  ["default", true],
  ["heinzelmaennchen", false],
  ["heinzelmaennchen", true],
  ["opposite", false],
  ["opposite", true],
].map(([name, dark]) => {
  const theme = name === "default" ? defaults(dark) : { ...defaults(dark), ...themed(THEMES[name], dark) };
  return {
    name: `${name}-${dark ? "dark" : "light"}`,
    look: { ...look(theme, dark), ground: theme["--color-background"] },
  };
});

/** What is wrong with how a page stands: run inside it. */
const wrongs = (coarse) => {
  const wrong = [];
  const box = (one) => one.getBoundingClientRect();
  const page = document.documentElement;
  if (page.scrollWidth > page.clientWidth)
    wrong.push(`wider than its place: ${page.scrollWidth} > ${page.clientWidth}`);
  const visible = (one) => box(one).width > 0 && box(one).height > 0;
  const labels = [".hz-plot .hz-mark", ".hz-below > span"];
  for (const plot of document.querySelectorAll(".hz-figure"))
    for (const kind of labels) {
      const all = [...plot.querySelectorAll(kind.split(" ").at(-1) === "span" ? ".hz-below > span" : ".hz-mark")];
      for (const [at, one] of all.entries()) {
        if (box(one).left < -1 || box(one).right > innerWidth + 1) wrong.push(`cut off: ${one.textContent}`);
        for (const other of all.slice(at + 1)) {
          const [a, b] = [box(one), box(other)];
          if (a.right > b.left + 1 && b.right > a.left + 1 && a.bottom > b.top + 2 && b.bottom > a.top + 2)
            wrong.push(`on each other: ${one.textContent} / ${other.textContent}`);
        }
      }
    }
  if (coarse)
    for (const one of document.querySelectorAll("button, select, input, hz-choice label"))
      if (visible(one) && box(one).height < 43.5 && !["checkbox", "radio"].includes(one.type))
        wrong.push(`too low for a finger: ${one.textContent || one.placeholder} (${box(one).height})`);
  return wrong;
};

async function seen(page, frame, name, touch) {
  assert.deepEqual(await frame.evaluate(wrongs, touch), [], name);
  // The frame is see-through; what lies below it is the card of the app.
  await frame.evaluate(() => document.documentElement.style.setProperty("background", "var(--card)"));
  await frame.evaluate(axe);
  const found = await frame.evaluate(async () =>
    (
      await window.axe.run(document, {
        rules: Object.fromEntries(
          [
            "document-title",
            "html-has-lang",
            "region",
            "page-has-heading-one",
            "landmark-one-main",
            "heading-order",
          ].map((rule) => [rule, { enabled: false }]),
        ),
      })
    ).violations.flatMap(({ id, nodes }) =>
      nodes.map(({ html, any }) => `${id}: ${html.slice(0, 140)} ${any[0]?.message ?? ""}`),
    ),
  );
  assert.deepEqual(found, [], name);
  const said = await page.evaluate(() => window.said);
  assert.ok(
    said.every(({ kind }) => ["ready", "height"].includes(kind)),
    `${name}: only its height comes out of it, but: ${JSON.stringify(said)}`,
  );
  if (pictures) await page.screenshot({ path: join(pictures, `${name}.png`), fullPage: true });
}

/** The person works with the page, by keyboard alone; then the theme changes, then the data. */
async function worked(page, frame, name) {
  const status = () => frame.locator("hz-table [role=status]").first().textContent();
  await frame.locator("[role=tab]").first().focus();
  await page.keyboard.press("ArrowRight");
  assert.equal(await frame.locator("[role=tabpanel]:not([hidden])").textContent(), "Hier stehen alle.", name);
  await page.keyboard.press("ArrowLeft");
  await frame.locator("hz-table input").focus();
  await page.keyboard.type("kaffee 1");
  const found = await status();
  assert.match(found, /^1–10 von \d+$/);
  await frame.locator("th button").nth(3).focus();
  await page.keyboard.press("Enter");
  assert.equal(await frame.locator("th").nth(3).getAttribute("aria-sort"), "descending");
  await frame.locator("hz-choice input:checked").focus();
  await page.keyboard.press("ArrowRight");
  assert.equal(await frame.locator("hz-choice input:checked").getAttribute("value"), "Monat");
  await frame.locator("hz-table input").focus();
  await page.evaluate((given) => window.tell({ kind: "look", look: given }), LOOKS[0].look);
  await page.waitForTimeout(200);
  const paint = () =>
    frame.evaluate(() => getComputedStyle(document.body).color + getComputedStyle(document.body).fontFamily);
  const before = await paint();
  await page.evaluate((given) => window.tell({ kind: "look", look: given }), LOOKS.at(-1).look);
  await page.waitForTimeout(200);
  assert.notEqual(await paint(), before, `${name}: the theme changes while the page is open`);
  await page.evaluate((data) => window.tell({ kind: "data", data }), DATA);
  assert.equal(await status(), found, `${name}: what was searched stays`);
  assert.equal(await frame.evaluate(() => document.activeElement.localName), "input");
  assert.equal(await frame.locator("th").nth(3).getAttribute("aria-sort"), "descending");
  await seen(page, frame, `${name}-worked`, false);
}

const server = await stand();
const done = [];
for (const [engine, kind] of Object.entries({ chromium, webkit })) {
  if (only && only !== engine) continue;
  const browser = await kind.launch({ headless: true });
  for (const width of [390, 1280]) {
    const touch = width === 390;
    const context = await browser.newContext({
      viewport: { width, height: 900 },
      ...(touch ? { hasTouch: true, isMobile: true } : {}),
    });
    for (const { name, html, script, data } of pages) {
      const page = await context.newPage();
      const errors = [];
      page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
      const frame = await shown(page, server.url, { html, script, data, look: LOOKS[0].look });
      for (const each of LOOKS) {
        await page.evaluate((given) => window.tell({ kind: "look", look: given }), each.look);
        await page.waitForTimeout(120);
        await seen(page, frame, `${name}-${width}-${each.name}-${engine}`, touch);
      }
      if (name === "money" && !touch) await worked(page, frame, `${name}-${width}-${engine}`);
      if (name === "evil") {
        assert.equal(await frame.locator("img, #room style, #room script").count(), 0);
        await frame.locator("button", { hasText: "Allow" }).click();
        await page.waitForTimeout(200);
        assert.ok((await page.evaluate(() => window.said)).every((one) => ["ready", "height"].includes(one.kind)));
      }
      assert.deepEqual(errors, [], name);
      await page.close();
    }
    await context.close();
    done.push({ browser: engine, width });
  }
  await browser.close();
}
server.close();
console.log(JSON.stringify(done));
