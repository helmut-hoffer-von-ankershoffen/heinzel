// A footer pane under a finger in Chromium and WebKit: a tap beside it closes it (also on a frame, which gets nothing
// of that tap), a scroll does not, frames in the pane and in a dialog stay pressable, its Close is 44px, hands the focus
// back and stays in view in a long pane, and with a mouse there is no Close.
// Optional argument: a directory for a picture of the open pane.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const [shots] = process.argv.slice(2);
if (shots) mkdirSync(shots, { recursive: true });
const server = await journeyServer("pane-close");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const origin = `http://127.0.0.1:${address.port}`;
const engines = [chromium, webkit];
let ways = 0;

async function walk(engine) {
  const browser = await engine.launch();
  const where = engine.name();
  // Playwright's WebKit hands a tap's touch and pointer events into a frame whatever `pointer-events` says (also with
  // no pane at all), so there only what presses counts: the mouse's press and the click.
  const presses = where === "webkit" ? / (mousedown|click)$/ : /./;
  try {
    const phone = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
    const page = await browser.newPage(phone);
    const errors = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    await page.goto(`${origin}/e2e/pane-close.html`);
    const opener = page.getByRole("button", { name: /Audio visualizer/ });
    const pane = page.getByRole("region", { name: "Audio visualizer" });
    const tap = async (locator, position) => {
      const box = await locator.boundingBox();
      assert(box);
      await page.touchscreen.tap(box.x + (position?.x ?? box.width / 2), box.y + (position?.y ?? box.height / 2));
    };
    const opened = async () => {
      await tap(opener);
      await pane.waitFor();
    };
    const got = (name) => page.evaluate((name) => window.pressed.filter((entry) => entry.startsWith(name)), name);
    const video = page.locator('iframe[title="Video"]');
    // Without a kept pane a tap reaches the frame: the report that stays empty below does work.
    await page.frameLocator('iframe[title="Video"]').getByRole("button").waitFor();
    await tap(video);
    await page.waitForFunction(() => window.pressed.includes("beneath click"));
    const beside = {
      words: () => tap(page.getByText("Words beneath")),
      bar: () => tap(page.locator("header"), { x: 20, y: 28 }),
      frame: () => tap(video),
      "frame edge": () => tap(video, { x: 8, y: 8 }),
      opener: () => tap(opener),
      button: () => tap(page.getByRole("button", { name: /Beneath/ })),
    };
    for (const [name, away] of Object.entries(beside)) {
      await opened();
      await page.evaluate(() => {
        window.pressed.splice(0);
        // Asked well before the frames are free again: a pane that waits for them is still there.
        const ask = () => setTimeout(() => (window.lingers = !!document.querySelector("[data-footer-pane]")), 150);
        // Playwright's WebKit keeps a frame tap's pointer events in the frame: there the mouse's press is the first.
        for (const type of ["pointerup", "mousedown"]) addEventListener(type, ask, { capture: true, once: true });
        window.lingers = undefined;
      });
      await away();
      await pane
        .waitFor({ state: "detached", timeout: 3000 })
        .catch(() => assert.fail(`${where}: still open after: ${name}`));
      // A frame tells of its presses a moment later.
      await page.waitForTimeout(300);
      assert.equal(await page.evaluate(() => window.lingers), false, `${where}: not gone at once after: ${name}`);
      const reached = (await got("beneath")).filter((entry) => presses.test(entry));
      assert.deepEqual(reached, [], `${where}: the frame got the tap that closed the pane: ${name}`);
    }
    ways = Object.keys(beside).length;
    // Right after a tap beside it the next tap counts: the opener opens the pane again.
    await opened();
    await beside.words();
    await page.waitForTimeout(100);
    await tap(opener);
    await page.waitForTimeout(600);
    assert.equal(await pane.count(), 1, `${where}: the opener tapped 100 ms later did not open the pane`);
    await tap(opener);
    await pane.waitFor({ state: "detached" });
    // As the app's other bar menus: the tap that closes it also presses what it lands on.
    await page.getByRole("button", { name: "Beneath 1" }).waitFor();

    await opened();
    for (const [title, name] of [
      ["In the pane", "pane"],
      ["In a dialog", "dialog"],
    ]) {
      await page.frameLocator(`iframe[title="${title}"]`).getByRole("button").waitFor();
      await tap(page.locator(`iframe[title="${title}"]`));
      await page
        .waitForFunction((entry) => window.pressed.includes(entry), `${name} click`, { timeout: 3000 })
        .catch(() => assert.fail(`${where}: the frame ${title.toLowerCase()} is deaf`));
    }
    await page.waitForTimeout(500);
    await pane.waitFor();

    await page.evaluate(() => window.scrollBy(0, 200));
    await page.waitForFunction(() => window.scrollY > 0);
    await tap(pane.getByText("Plain words in the pane."));
    await pane.waitFor();
    if (shots) await page.screenshot({ path: `${shots}/pane-close-390-${where}.png` });
    const close = pane.getByRole("button", { name: "Close" });
    const box = await close.boundingBox();
    assert(box && box.width >= 44 && box.height >= 44, `${where}: Close is ${box?.width}x${box?.height}`);
    await tap(close);
    await pane.waitFor({ state: "detached" });
    await page.waitForFunction(
      () =>
        document.activeElement?.getAttribute("aria-label") === null &&
        document.activeElement?.closest("header") !== null,
    );

    // A phone held sideways, a long pane scrolled to its end: Close is still there to tap.
    const flat = await browser.newPage({ ...phone, viewport: { width: 844, height: 390 } });
    await flat.goto(`${origin}/e2e/pane-close.html?long`);
    await flat.getByRole("button", { name: /Audio visualizer/ }).tap();
    const tall = flat.getByRole("region", { name: "Audio visualizer" });
    await tall.waitFor();
    const scrolled = await tall.evaluate((section) => {
      section.parentElement.scrollTop = section.parentElement.scrollHeight;
      return section.parentElement.scrollTop;
    });
    assert(scrolled > 100, `${where}: the long pane scrolled only ${scrolled}px`);
    if (shots) await flat.screenshot({ path: `${shots}/pane-close-844-scrolled-${where}.png` });
    const reachable = await tall.getByRole("button", { name: "Close" }).evaluate((button) => {
      const { left, top, width, height } = button.getBoundingClientRect();
      return [top + 2, top + height / 2].every((y) => button.contains(document.elementFromPoint(left + width / 2, y)));
    });
    assert(reachable, `${where}: Close scrolled out of the long pane`);
    await tall.getByRole("button", { name: "Close" }).tap();
    await tall.waitFor({ state: "detached" });

    const desktop = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await desktop.goto(`${origin}/e2e/pane-close.html`);
    await desktop.getByRole("button", { name: /Audio visualizer/ }).click();
    const wide = desktop.getByRole("region", { name: "Audio visualizer" });
    await wide.waitFor();
    assert.equal(await wide.getByRole("button", { name: "Close" }).count(), 0);
    await desktop.keyboard.press("Escape");
    await wide.waitFor({ state: "detached" });
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

try {
  for (const engine of engines) await walk(engine);
  console.log(JSON.stringify({ browsers: engines.map((engine) => engine.name()), ways }));
} finally {
  await server.close();
}
