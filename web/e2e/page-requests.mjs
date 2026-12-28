// Page requests reach a real `hz ui` as the browser sent them, with this build's worker and after an earlier one
// (tests/e2e/page_requests_test.py, ADR 0046). argv: the app's URL, the browser, and the worker's file as it is served.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { chromium, webkit } from "playwright-core";
import { openAppWithSetupClosed, reportJourneyFailure } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";
import { until } from "./until.mjs";

const [address, engine, file] = process.argv.slice(2);
const url = new URL(address);
const token = new URLSearchParams(url.hash.slice(1)).get("token");
const current = readFileSync(file, "utf8");
// A worker that asks for pages itself, as builds before this one did.
const EARLIER = `
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  if (new URL(event.request.url).searchParams.has("hz-probe")) return;
  if (event.request.mode === "navigate")
    event.respondWith(fetch(event.request, { signal: new AbortController().signal }));
});`;

const outside = createServer((_, answer) => {
  answer.setHeader("Content-Type", "text/html");
  answer.end(`<!doctype html><title>Outside</title><a id="link" href="${url.origin}/#chat=helmi&text=Hello">open</a>`);
});
await new Promise((ready) => outside.listen(0, "127.0.0.1", ready));
const away = `http://localhost:${outside.address().port}/`;

const browser = await { chromium, webkit }[engine].launch();
let page;
const answers = [];
/** A browser nobody used before, with the app open in it. */
const open = async () => {
  page = await (await browser.newContext()).newPage();
  page.on("response", (answer) => {
    if (answer.request().isNavigationRequest() && answer.url().startsWith(url.origin)) answers.push(answer.status());
  });
  await openAppWithSetupClosed(page, url);
};
const appears = () =>
  page
    .getByRole("navigation")
    .first()
    .waitFor({ timeout: scaled(60_000) });
/** Wait until the page is under an active worker, which lets the browser ask by itself (`own`), or does not. */
const worker = async (own) => {
  let seen;
  const look = (from) =>
    from.evaluate(async () => {
      const kept = await navigator.serviceWorker.getRegistration("/");
      const preload = await kept?.navigationPreload.getState();
      return {
        state: kept?.active?.state,
        controlled: Boolean(navigator.serviceWorker.controller),
        asks: preload?.enabled,
      };
    });
  const holds = async () => {
    seen = await look(page);
    // WebKit can leave a page that loads while its worker becomes "activated" with the word "activating" for good
    // (7 of 45 tries on GitHub: the worker was done after a millisecond and answered). A page opened now knows.
    if (engine === "webkit" && seen.state === "activating") {
      const later = await page.context().newPage();
      await later.goto(`${url.origin}/favicon.svg`);
      seen.state = (await look(later)).state;
      await later.close();
    }
    return seen.state === "activated" && seen.controlled && (own === undefined || seen.asks === own);
  };
  await until(holds, { timeout: scaled(20_000), message: "no such worker" }).catch((error) => {
    throw new Error(`${error.message} (${own}): ${JSON.stringify(seen)}`);
  });
};
const follow = async (first = () => {}) => {
  await page.goto(away);
  answers.length = 0;
  page.once("response", first);
  await page.locator("#link").click();
  await page.waitForLoadState("load");
};

try {
  await open();
  await worker();
  await page.reload(); // under the worker from its first request on
  await appears();
  await follow();
  assert.deepEqual(answers, [403], "hz answers the browser's own request");

  // An installed worker of an earlier build, while hz is already this one.
  writeFileSync(file, EARLIER);
  await open();
  await worker(false);
  // Its answer to the first request below is its last: from then on the file is this build's, as after an update.
  await follow(() => writeFileSync(file, current));
  await appears();
  assert.equal(new URL(page.url()).hash.includes("text"), false, "opened only");
  assert.equal(new URL(page.url()).search.includes("hz-probe"), false, "at its own address");
  await worker(true);
  await follow();
  assert.deepEqual(answers, [403], "the new worker came by itself");
  process.stdout.write(`${JSON.stringify({ pageRequests: "verified" })}\n`);
} catch (error) {
  await reportJourneyFailure(page, token, error);
} finally {
  writeFileSync(file, current);
  await browser.close();
  outside.close();
}
