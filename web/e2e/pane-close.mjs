// A footer pane under a finger in WebKit at 390px: a tap beside it closes it (also on a frame, which tells the page
// nothing), a scroll does not, its Close is 44px and hands the focus back, and with a mouse there is no Close.
// Optional argument: a directory for a picture of the open pane.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const [shots] = process.argv.slice(2);
if (shots) mkdirSync(shots, { recursive: true });
const server = await journeyServer("pane-close");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const url = `http://127.0.0.1:${address.port}/e2e/pane-close.html`;
const browser = await webkit.launch();
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.goto(url);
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
  const beside = {
    words: () => tap(page.getByText("Words beneath")),
    bar: () => tap(page.locator("header"), { x: 20, y: 28 }),
    frame: () => tap(page.locator("iframe")),
    "frame edge": () => tap(page.locator("iframe"), { x: 2, y: 2 }),
    opener: () => tap(opener),
    button: () => tap(page.getByRole("button", { name: /Beneath/ })),
  };
  for (const [name, away] of Object.entries(beside)) {
    await opened();
    await away();
    await pane.waitFor({ state: "detached", timeout: 3000 }).catch(() => assert.fail(`still open after: ${name}`));
  }
  // As the app's other bar menus: the tap that closes it also presses what it lands on.
  await page.getByRole("button", { name: "Beneath 1" }).waitFor();

  await opened();
  await page.evaluate(() => window.scrollBy(0, 200));
  await page.waitForFunction(() => window.scrollY > 0);
  await tap(pane.getByText("Plain words in the pane."));
  await pane.waitFor();
  if (shots) await page.screenshot({ path: `${shots}/pane-close-390.png` });
  const close = pane.getByRole("button", { name: "Close" });
  const box = await close.boundingBox();
  assert(box && box.width >= 44 && box.height >= 44, `Close is ${box?.width}x${box?.height}`);
  await tap(close);
  await pane.waitFor({ state: "detached" });
  await page.waitForFunction(
    () =>
      document.activeElement?.getAttribute("aria-label") === null && document.activeElement?.closest("header") !== null,
  );

  const desktop = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await desktop.goto(url);
  await desktop.getByRole("button", { name: /Audio visualizer/ }).click();
  const wide = desktop.getByRole("region", { name: "Audio visualizer" });
  await wide.waitFor();
  assert.equal(await wide.getByRole("button", { name: "Close" }).count(), 0);
  await desktop.keyboard.press("Escape");
  await wide.waitFor({ state: "detached" });
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ browser: "webkit", ways: Object.keys(beside).length }));
} finally {
  await browser.close();
  await server.close();
}
