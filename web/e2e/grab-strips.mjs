// A strip of pages follows the mouse in real Chromium and WebKit: Core's card and a plugin's own strip. It moves with
// the pointer, settles on the next page or springs back, turns on a flick, presses nothing when it is let go, and a
// click, a link and a double click still do what they did. Prints one JSON line.
import assert from "node:assert/strict";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const server = await journeyServer("grab-strips");
await server.listen();
const root = server.resolvedUrls.local[0].replace(/\/$/, "");
const result = { engines: [], strips: [], errors: [] };

async function drive(page, where) {
  const strip = page.locator(`#${where} [data-view-strip]`);
  const left = () => strip.evaluate((element) => element.scrollLeft);
  const step = await strip.evaluate((element) => element.children[1].offsetLeft - element.children[0].offsetLeft);
  const rests = async (at, why) => {
    await page.waitForFunction(
      ([id, goal]) => {
        const element = document.querySelector(`#${id} [data-view-strip]`);
        return Math.abs(element.scrollLeft - goal) < 1 && element.style.cursor === "";
      },
      [where, at * step],
      { timeout: 5000 },
    );
    await page.waitForTimeout(150);
    assert.ok(Math.abs((await left()) - at * step) < 1, `${where}: ${why}: ${await left()}, not ${at * step}`);
  };
  const box = await strip.boundingBox();
  const [x, y] = [box.x + box.width * 0.6, box.y + 14];
  const pull = async (by, { from = [x, y], pause = 120 } = {}) => {
    await page.mouse.move(...from);
    await page.mouse.down();
    for (let i = 1; i <= 8; i += 1) await page.mouse.move(from[0] + (by * i) / 8, from[1]);
    await page.waitForTimeout(pause); // it rests, so this is no flick
  };

  await pull(-140);
  assert.ok(Math.abs((await left()) - 140) < 2, `${where}: the strip follows the pointer: ${await left()}`);
  await page.mouse.up();
  await rests(1, "a pull of a third turns the page");
  await pull(-30);
  await page.mouse.up();
  await rests(1, "a short pull springs back");
  // A flick is short and quick. A busy computer may send its events late: only one that was quick by the page's own
  // clock counts, and what was too slow for one springs back, so it can be tried again.
  await page.evaluate(() => {
    for (const type of ["pointerdown", "pointermove", "pointerup"])
      window.addEventListener(
        type,
        (event) => {
          if (type === "pointerdown") globalThis.press = { down: event.timeStamp, x: event.clientX };
          else if (type === "pointerup") globalThis.press.up = event.timeStamp;
          else if (globalThis.press && Math.abs(event.clientX - globalThis.press.x) === 50)
            globalThis.press.moved ??= event.timeStamp;
        },
        true,
      );
  });
  let quick = false;
  for (let tries = 0; tries < 12 && !quick; tries += 1) {
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x - 50, y);
    await page.mouse.up();
    const { down, moved, up } = await page.evaluate(() => globalThis.press);
    quick = moved - down < 120 && up - moved < 70;
    if (!quick) await page.waitForTimeout(900);
  }
  assert.ok(quick, `${where}: this computer never got a flick through in time`);
  await rests(2, "a flick turns the page");
  await pull(-200);
  await page.mouse.up();
  await rests(2, "the last page stays");
  // This pull ends beside the strip, where a browser scrolls by itself for somebody who marks text.
  await pull(260, { pause: 400 });
  // Read where a frame is drawn: between two frames it may be wherever the browser scrolled it.
  const pulled = await strip.evaluate(
    (element) => new Promise((done) => requestAnimationFrame(() => done(element.scrollLeft))),
  );
  assert.ok(Math.abs(pulled - (2 * step - 260)) < 2, `${where}: it stays with the pointer: ${pulled}, ${2 * step}`);
  await page.mouse.up();
  await rests(1, "a pull back turns back");

  // On a button and on a link: a pull presses nothing, a click does.
  const press = page.locator(`#${where}`).getByRole("button", { name: "Press Second" });
  const link = page.locator(`#${where}`).getByRole("link", { name: "Read about page Second" });
  for (const target of [press, link]) {
    const at = await target.boundingBox();
    await pull(-140, { from: [at.x + at.width / 2, at.y + at.height / 2] });
    await page.mouse.up();
    await rests(2, "a pull may start on a control");
    assert.deepEqual(await page.evaluate(() => [globalThis.pressed.length, location.hash]), [0, ""], where);
    await pull(200);
    await page.mouse.up();
    await rests(1, "and back");
  }
  await press.click();
  await link.click();
  assert.deepEqual(await page.evaluate(() => [globalThis.pressed.length, location.hash]), [1, "#elsewhere"], where);
  await page.locator(`#${where} [data-words]`, { hasText: "Second" }).dblclick({ position: { x: 12, y: 8 } });
  assert.equal(await page.evaluate(() => getSelection().toString().trim()), "Words", `${where}: a double click marks`);
  await rests(1, "nothing moved");
  await page.evaluate(() => {
    globalThis.pressed.length = 0;
    history.replaceState(null, "", location.pathname);
  });
}

// Both engines and both strips at the same time, each strip on a page of its own: one after the other took 22 seconds.
async function tryOut(browser, name, where) {
  const page = await (await browser.newContext({ viewport: { width: 900, height: 700 } })).newPage();
  page.on("pageerror", (error) => result.errors.push(`${name}: ${error.message}`));
  await page.goto(`${root}/e2e/grab-strips.html`);
  await page.locator("#plugin").waitFor();
  await drive(page, where);
  if (where === "core")
    assert.equal(await page.locator("#core").getByRole("tab", { selected: true }).getAttribute("aria-label"), "Second");
}

const strips = ["core", "plugin"];
const engines = [chromium, webkit];
try {
  await Promise.all(
    engines.map(async (engine) => {
      const browser = await engine.launch();
      try {
        await Promise.all(strips.map((where) => tryOut(browser, engine.name(), where)));
      } finally {
        await browser.close();
      }
    }),
  );
  result.engines = engines.map((engine) => engine.name());
  result.strips = strips;
} finally {
  await server.close();
}
console.log(JSON.stringify(result));
