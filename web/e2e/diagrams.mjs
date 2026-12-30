// Diagrams in a text, as the build makes them and under the policy of hz's own page: every kind in English and German,
// one that is being written, wrong, hostile and far too large ones, the large view with its zoom, and saving. In
// Chromium and WebKit, on a computer and a phone, light and dark.
// Arguments: the page's Content-Security-Policy, and optionally a directory for pictures.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { extname, join, normalize } from "node:path";
import { isDeepStrictEqual } from "node:util";
import { chromium, webkit } from "playwright-core";
import { build } from "vite";
import { block, ENGLISH, GERMAN, text } from "../src/test/diagramKinds.ts";
import { scaled } from "./timing.mjs";

const [policy, pictures] = process.argv.slice(2);
assert.ok(policy?.includes("script-src 'self'"), "usage: diagrams.mjs POLICY [PICTURE_DIR]");
if (pictures) mkdirSync(pictures, { recursive: true });
const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");

const outDir = mkdtempSync(join(tmpdir(), "hz-diagrams-"));
await build({
  logLevel: "error",
  build: { outDir, emptyOutDir: true, rolldownOptions: { input: "e2e/diagrams.html" } },
});
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml" };
const server = createServer((request, answer) => {
  const { pathname } = new URL(request.url, "http://localhost");
  if (pathname.startsWith("/api/")) return answer.writeHead(404).end("{}");
  try {
    const body = readFileSync(join(outDir, normalize(pathname)));
    const type = TYPES[extname(pathname)] ?? "application/octet-stream";
    answer.writeHead(200, { "Content-Type": type, "Content-Security-Policy": policy }).end(body);
  } catch {
    answer.writeHead(404).end();
  }
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const origin = `http://127.0.0.1:${server.address().port}`;

const SIZES = { computer: { width: 1280, height: 900 }, phone: { width: 390, height: 844 } };
const DRAWN = '[data-diagram="drawn"]';
const row = (count, line) => Array.from({ length: count }, (_, at) => line(at)).join("\n");
const HOSTILE = [
  `flowchart LR\n${row(3000, (at) => `a${at} --> a${at + 1}`)}`,
  `flowchart LR\n${row(60, (at) => `s${at}`).replaceAll("\n", " & ")} --> ${row(60, (at) => `t${at}`).replaceAll("\n", " & ")}`,
  `flowchart TD\n${row(400, (at) => `n${at % 150} --> n${(at * 37 + 11) % 150}`)}`,
];
const EVIL = `%%{init: {"securityLevel":"loose","htmlLabels":true,"themeCSS":"*{background:url(https://evil.invalid/c)}"}}%%
flowchart TD
  A["<img src='https://evil.invalid/a.png' onerror='window.hurt=1'>"] --> B["<script>window.hurt=1</script>"]
  style A fill:url(https://evil.invalid/f)
  click A "javascript:window.hurt=1"
  click B "https://evil.invalid/b"`;

async function walk(page, { engine, size, mode, outside, broken }) {
  const show = (said, state) => page.evaluate(([words, how]) => window.show(words, how), [said, state]);
  const shot = async (name) => {
    if (!pictures) return;
    await page.screenshot({ path: `${pictures}/${engine}-${size}-${mode}-${name}.jpg`, quality: 85 });
  };
  const still = () => page.waitForFunction(() => document.getAnimations().every((one) => one.playState !== "running"));
  const drawn = async (count) => {
    await page.waitForFunction(
      ([mark, many]) => {
        const all = [...document.querySelectorAll(`${mark} img`)];
        return all.length === many && all.every((one) => one.complete && one.naturalWidth > 0);
      },
      [DRAWN, count],
      { timeout: scaled(20_000) },
    );
    await still();
  };
  const within = () =>
    page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
  const clean = async (where) => {
    const found = await page.evaluate(async () => (await window.axe.run(document)).violations.map(({ id }) => id));
    assert.deepEqual(found, [], `axe: ${where}`);
  };
  await page.evaluate(axe);

  // Nothing of Mermaid is fetched for a text without a diagram.
  await show("Nothing to draw here, only `words`.");
  assert.equal(outside.workers.length, 0, "no worker before the first diagram");

  for (const [language, kinds] of Object.entries({ english: ENGLISH, german: GERMAN })) {
    await show(text(kinds));
    await drawn(Object.keys(kinds).length);
    assert.equal(await page.locator("figcaption").count(), 0, `${language}: every kind is drawn`);
    assert.ok(await within(), "no diagram is wider than the page");
    for (const name of pictures ? Object.keys(kinds) : []) {
      await page.getByRole("heading", { name, exact: true }).evaluate((one) => one.scrollIntoView());
      await shot(`${language}-${name}`);
    }
  }
  assert.equal(outside.workers.length, 1, "one worker draws all of them");
  await show(block(ENGLISH.flowchart));
  await drawn(1);
  await page.getByRole("figure", { name: "How an invoice is paid" }).waitFor();
  await clean("a diagram");

  // On paper the drawing stands there, without its buttons.
  await page.emulateMedia({ media: "print" });
  assert.ok(await page.locator(`${DRAWN} img`).isVisible());
  assert.equal(await page.getByRole("button", { name: "Show the text" }).isVisible(), false);
  await page.emulateMedia({ media: null });

  // While it is written its text stands there; with its last line it is drawn, and nothing above it moves.
  const written = `This is how it goes:\n\n${block(GERMAN.sequence.replace("zwölf", "neun"))}`;
  const lines = written.split("\n");
  for (let end = 1; end < lines.length; end += 2) await show(lines.slice(0, end).join("\n"), "writing");
  await show(lines.slice(0, -1).join("\n"), "writing");
  await page.locator("pre", { hasText: "ab neun" }).waitFor(); // the page paints the words a moment after it has them
  assert.equal(await page.locator(DRAWN).count(), 0, "half a diagram is no drawing");
  const top = await page.getByText("This is how it goes:").boundingBox();
  await show(`${written}\n\nAnd so on`, "writing");
  await drawn(1);
  assert.deepEqual(await page.getByText("This is how it goes:").boundingBox(), top);
  const before = await page.locator(DRAWN).boundingBox();
  const frames = await page.evaluate(
    async ([words, mark]) => {
      const boxes = [];
      let committed = false;
      void window.show(words).then(() => {
        committed = true;
      });
      // Measure the live figure each frame. A locator can select the old figure just before React replaces it.
      do {
        await new Promise(requestAnimationFrame);
        const box = document.querySelector(mark)?.getBoundingClientRect();
        boxes.push(box ? { x: box.x, y: box.y, width: box.width, height: box.height } : null);
      } while (!committed);
      return boxes;
    },
    [`${written}\n\nAnd so on`, DRAWN],
  );
  for (const box of frames) assert.deepEqual(box, before, "the diagram stays in place in every frame");
  assert.deepEqual(await page.locator(DRAWN).boundingBox(), before, "nothing jumps at the answer's end");
  assert.equal(await page.locator("pre").count(), 0);

  // One that is wrong shows its text, why, and a way to have it mended.
  await show(block("flowchart TD\n  A[Open --> B"));
  await page.getByText(/can't be drawn\. Line 2: /).waitFor();
  assert.match(await page.locator("pre").textContent(), /A\[Open --> B/);
  await page.getByRole("button", { name: "Ask for a repair" }).waitFor();
  await clean("a wrong diagram");
  await shot("wrong");
  await show(block("---\ntitle: Plan: the week\n---\nflowchart TD\n  A --> B"));
  await page.getByText(/can't be drawn\. Line 2: Invalid YAML/).waitFor();
  await page.getByRole("button", { name: "Ask for a repair" }).waitFor();

  // Hostile ones: nothing runs, nothing is loaded, and the page never stands still.
  await page.evaluate(() => {
    window.longest = 0;
    let last = performance.now();
    window.beat = setInterval(() => {
      const now = performance.now();
      window.longest = Math.max(window.longest, now - last);
      last = now;
    }, 20);
  });
  await show([EVIL, ...HOSTILE].map(block).join("\n\n"));
  await page.waitForFunction((mark) => document.querySelectorAll(`${mark}, figcaption`).length === 4, DRAWN, {
    timeout: scaled(20_000),
  });
  assert.equal(await page.getByText("too large to draw").count(), 2);
  assert.equal(await page.evaluate(() => window.hurt), undefined);
  const longest = await page.evaluate(() => {
    clearInterval(window.beat);
    return window.longest;
  });
  assert.ok(longest < scaled(1_500), `the page stood still for ${longest} ms`);

  // The large view: whole at first, zoomed by the buttons, the keys and two fingers, moved, copied and saved.
  await show(block(ENGLISH.flowchart));
  await drawn(1);
  await page.getByRole("button", { name: "Enlarge: How an invoice is paid" }).first().click();
  const dialog = page.getByRole("dialog", { name: "How an invoice is paid" });
  const picture = dialog.locator("img");
  const until = async (is, what) => {
    // The page paints a movement a moment after the hand made it.
    for (const end = Date.now() + scaled(5_000); !(await is()); ) {
      assert.ok(Date.now() < end, what);
      await page.waitForTimeout(20);
    }
  };
  const grown = (least, what) => until(async () => (await picture.boundingBox()).width > least, what);
  await picture.waitFor();
  const area = dialog.getByRole("group", { name: /drag to move/ });
  const [room, whole] = [await area.boundingBox(), await picture.boundingBox()];
  assert.ok(whole.width <= room.width + 1 && whole.height <= room.height + 1, "all of it is seen at first");
  await clean("the large view");
  await shot("large");
  await dialog.getByRole("button", { name: "Closer" }).click();
  await page.keyboard.press("+");
  await grown(whole.width * 2, "two steps closer");
  const closer = await picture.boundingBox();
  const middle = [room.x + room.width / 2, room.y + room.height / 2];
  await page.mouse.move(...middle);
  await page.mouse.down();
  await page.mouse.move(middle[0] - 60, middle[1] - 30, { steps: 4 });
  await page.mouse.up();
  await until(async () => {
    const now = await picture.boundingBox();
    return now.x < closer.x - 20 || now.y < closer.y - 10;
  }, "it follows the finger");
  await shot("closer");
  await page.keyboard.press("0");
  await until(async () => isDeepStrictEqual(await picture.boundingBox(), whole), "all of it again");
  await area.evaluate((element) => {
    const box = element.getBoundingClientRect();
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    element.setPointerCapture = () => {};
    const send = (type, pointerId, away) =>
      element.dispatchEvent(
        new PointerEvent(type, { pointerId, clientX: x + away, clientY: y, bubbles: true, pointerType: "touch" }),
      );
    send("pointerdown", 11, -30);
    send("pointerdown", 12, 30);
    for (const away of [40, 60, 90]) {
      send("pointermove", 11, -away);
      send("pointermove", 12, away);
    }
    send("pointerup", 11, -90);
    send("pointerup", 12, 90);
  });
  await grown(whole.width * 2, "two fingers bring it closer");
  for (const [name, ending, begins] of [
    ["Save as SVG", "svg", "<svg"],
    ["Save as PNG", "png", "\x89PNG"],
  ]) {
    const [download] = await Promise.all([page.waitForEvent("download"), dialog.getByRole("button", { name }).click()]);
    assert.equal(download.suggestedFilename(), `How-an-invoice-is-paid.${ending}`);
    const saved = readFileSync(await download.path(), "latin1");
    assert.ok(saved.startsWith(begins), `${name} is one`);
    assert.doesNotMatch(saved.slice(0, 100_000), /<script|<a |foreignObject/);
    if (pictures) await download.saveAs(`${pictures}/${engine}-${size}-${mode}-saved.${ending}`);
  }
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });

  // Another theme: the same diagram in its colours.
  const source = () => page.locator(`${DRAWN} img`).getAttribute("src");
  const old = await source();
  await page.evaluate(() => document.documentElement.classList.toggle("dark"));
  await page.waitForFunction(([mark, was]) => document.querySelector(`${mark} img`)?.src !== was, [DRAWN, old]);

  assert.deepEqual(outside.asked, [], "nothing is asked of anybody else");
  assert.deepEqual(broken, [], "no error and nothing against the policy");
}

const done = [];
try {
  for (const [engine, browserType] of Object.entries({ chromium, webkit })) {
    const browser = await browserType.launch();
    for (const [size, viewport] of Object.entries(SIZES)) {
      for (const mode of ["light", "dark"]) {
        const context = await browser.newContext({
          viewport,
          hasTouch: size === "phone",
          deviceScaleFactor: size === "phone" ? 2 : 1,
          reducedMotion: "no-preference",
        });
        const page = await context.newPage();
        const [outside, broken] = [{ asked: [], workers: [] }, []];
        page.on("request", (request) => {
          const url = request.url();
          if (!url.startsWith(origin) && !/^(?:data|blob):/.test(url)) outside.asked.push(url);
          if (url.includes("draw.worker")) outside.workers.push(url);
        });
        page.on("pageerror", (error) => broken.push(String(error)));
        page.on("console", (said) => /Content Security Policy|Refused/.test(said.text()) && broken.push(said.text()));
        await page.goto(`${origin}/e2e/diagrams.html?mode=${mode}`);
        await page.waitForFunction(() => typeof window.show === "function");
        await walk(page, { engine, size, mode, outside, broken });
        done.push(`${engine}-${size}-${mode}`);
        await context.close();
      }
    }
    await browser.close();
  }
} finally {
  server.close();
  rmSync(outDir, { recursive: true });
}
console.log(JSON.stringify(done));
