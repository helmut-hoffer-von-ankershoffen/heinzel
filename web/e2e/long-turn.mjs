// A long chat turn against a real isolated `hz ui` with a scripted model (tests/e2e/web_long_turn_test.py): thirty steps
// finish, a Stop ends another turn within two seconds and keeps what is there, and the next message works at once.
// argv: the app's URL and the browser; each runs at a desktop's and a phone's width. HZ_LONG_TURN_PICTURES: a folder for pictures of the running turn.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed, openOrCreateHeinzel, reportJourneyFailure } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const require = createRequire(import.meta.url);
const [address, engine] = process.argv.slice(2);
const url = new URL(address);
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
url.pathname = "/doctor";
const step = Number(process.env.HZ_LONG_TURN_STEP ?? "0.05") * 1000;
const pictures = process.env.HZ_LONG_TURN_PICTURES;
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");

async function accessible(page, selector) {
  await page.evaluate(axe);
  const violations = await page.evaluate(async (selector) => {
    const found = await window.axe.run(document.querySelector(selector), {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    });
    return found.violations.map((item) => `${item.id}: ${item.nodes.map((n) => n.target.join(" ")).join("; ")}`);
  }, selector);
  assert.deepEqual(violations, [], `axe in ${selector}`);
}

/** The whole journey at one width; the second one finds the Heinzel the first one made. */
async function journey(page, width) {
  const phone = width < 700;
  const picture = (name) =>
    pictures ? page.screenshot({ path: `${pictures}/${name}-${engine}-${width}.png` }) : Promise.resolve();
  const chat = page.getByRole("complementary", { name: "Chat" });
  const composer = heinzelComposer(page);
  const send = chat.getByRole("button", { name: "Send", exact: true });
  const stop = chat.getByRole("button", { name: "Stop", exact: true });
  const shown = (text) => chat.locator('[data-message-speaker="heinzel"]').filter({ hasText: text }).last();

  await openAppWithSetupClosed(page, url);
  await openOrCreateHeinzel(page, "Read my thirty letters.");

  // Thirty steps, far more than the old limit of twelve, and the answer.
  await send.click();
  await stop.waitFor();
  assert.equal(await send.count(), 0, "Stop stands in the place of Send");
  await page.waitForTimeout(step * 8);
  await picture("running");
  await accessible(page, '[aria-label="Chat"] form');
  await shown("All thirty letters are read.").waitFor({ timeout: scaled(60_000) + step * 40 });
  await send.waitFor();

  // A Stop keeps the words that were written, and the next message is answered at once.
  const stopped = await chat.getByText("Stopped by you").count();
  await composer.fill("Write me a poem.");
  await send.click();
  await chat
    .locator("[data-streaming]")
    .getByText("The gate stands open")
    .waitFor({ timeout: scaled(20_000) });
  await stop.waitFor();
  const pressed = Date.now();
  await (phone ? stop.tap() : page.keyboard.press("Escape"));
  await chat
    .getByText("Stopped by you")
    .nth(stopped)
    .waitFor({ timeout: scaled(5000) });
  const took = Date.now() - pressed;
  assert.ok(took < scaled(2000), `the Stop showed after ${took} ms`);
  assert.ok(await shown("The gate stands open").isVisible(), "what was written stays");
  await picture("stopped");
  await accessible(page, '[aria-label="Chat"] form');
  await composer.fill("Are you there?");
  await send.click();
  await shown("I am here.").waitFor({ timeout: scaled(20_000) });
  assert.equal(await chat.getByText("Not answered").count(), 0, "nothing had to be set aside");
  return took;
}

const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const stopMs = {};
let page;
try {
  for (const width of [1440, 390]) {
    const phone = width < 700;
    const context = await browser.newContext({
      serviceWorkers: "block",
      viewport: { width, height: phone ? 844 : 900 },
      ...(phone ? { hasTouch: true, isMobile: true } : {}),
    });
    page = await context.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    stopMs[width] = await journey(page, width);
    assert.deepEqual(errors, []);
    await context.close();
  }
  process.stdout.write(`${JSON.stringify({ longTurn: "verified", stopMs })}\n`);
} catch (error) {
  await reportJourneyFailure(page, token, error);
} finally {
  await browser.close();
}
