// A new build's service worker whose old-cache cleanup never finishes must not hold page requests (ADR 0046, "Bounded
// waits in the service worker"). While a worker is "activating", every navigation of its origin waits for it; the old
// worker held activation on caches.keys(), so one Cache Storage call that never settled stalled the app for good.
// node sw-activation-bound.mjs [SW_FILE]: real browsers (WebKit and Chromium), a loopback server, no other origin.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { chromium, webkit } from "playwright-core";
import { until } from "./until.mjs";

const source = readFileSync(process.argv[2] ?? new URL("../public/sw.js", import.meta.url), "utf8");
// The same worker as a new build (a new BUILD stamp, so the browser installs it) whose cleanup never answers.
const hanging = `caches.keys = () => new Promise(() => {});\n${source.replace(/const BUILD = "[^"]*";/, 'const BUILD = "next";')}`;
assert.notEqual(hanging.indexOf('const BUILD = "next";'), -1, "sw.js has no BUILD stamp to replace");
// A navigation answered by a healthy server takes milliseconds; a stalled one never ends. The new worker may hold it
// for its claim bound at most.
const ANSWERED_MS = 8_000;

const PAGE = "<!doctype html><title>hz</title><p>page</p><script>navigator.serviceWorker.register('/sw.js')</script>";
let worker = source;
const answered = [];
const OFFLINE_PATH = "/offline.html";
const server = createServer((req, res) => {
  const path = new URL(req.url, "http://127.0.0.1").pathname;
  answered.push(path);
  const [body, type] =
    path === "/sw.js"
      ? [worker, "text/javascript"]
      : path === "/offline.html"
        ? ["<!doctype html><p>offline</p>", "text/html"]
        : path === "/" || path === "/next"
          ? [PAGE, "text/html"]
          : ["x", "text/plain"];
  res.writeHead(200, { "Content-Type": type, "Cache-Control": "no-cache" }).end(body);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const origin = `http://127.0.0.1:${server.address().port}`;

// A browser whose worker is stuck can leave a page call or the close hanging for minutes (Chromium did, after the
// stalled navigation): each is given up after LATE_MS so both engines report and the run ends.
const LATE_MS = 5_000;
function late(work, fallback) {
  let timer;
  const given = new Promise((resolve) => {
    timer = setTimeout(() => resolve(fallback), LATE_MS);
  });
  return Promise.race([work.catch(() => fallback), given]).finally(() => clearTimeout(timer));
}
const state = (page, previous) =>
  late(
    page.evaluate(async (previous) => {
      const registration = await navigator.serviceWorker.getRegistration();
      return {
        controlled: Boolean(navigator.serviceWorker.controller),
        replaced: Boolean(previous && registration?.active && registration.active !== previous),
        active: registration?.active?.state ?? null,
        installing: registration?.installing?.state ?? null,
        waiting: registration?.waiting?.state ?? null,
      };
    }, previous),
    { unknown: `the page did not answer in ${LATE_MS} ms` },
  );
/** True once the server has answered `path` more than `count` times in all; false after 15 s without. */
function served(path, count) {
  const end = Date.now() + 15_000;
  return new Promise((resolve) => {
    const check = () => {
      if (answered.filter((p) => p === path).length > count) resolve(true);
      else if (Date.now() > end) resolve(false);
      else setTimeout(check, 50);
    };
    check();
  });
}
/** Wait until the page is controlled ("controlled"), its worker is "activated" ("activated"), or the new worker of an
 * update left "installing" and "waiting" for the active slot ("promoted": then it is "activating" or "activated"). */
const HOLDS = {
  controlled: (s) => s.controlled === true,
  activated: (s) => s.active === "activated",
  promoted: (s) => s.replaced && !s.installing && !s.waiting,
};
async function reach(page, condition, what, previous) {
  let last;
  await until(
    async () => {
      last = await state(page, previous);
      return HOLDS[condition](last);
    },
    { timeout: 15_000, interval: 100, message: `${what}` },
  ).catch((error) => {
    throw new Error(`${error.message}: still ${JSON.stringify(last)}`);
  });
}

const failures = [];
try {
  // One engine at a time: both share the one server and its worker variable.
  for (const [name, engine] of [
    ["webkit", webkit],
    ["chromium", chromium],
  ]) {
    worker = source;
    const browser = await engine.launch();
    try {
      const context = await browser.newContext({ serviceWorkers: "allow" });
      const page = await context.newPage();
      await page.goto(`${origin}/`);
      await reach(page, "activated", `${name}: the first worker never activated`);
      // WebKit can leave the destination document's worker snapshot at "activating" even after the navigation
      // completes. Observe the same registration from the original page throughout the update.
      const previous = await page.evaluateHandle(async () => (await navigator.serviceWorker.getRegistration()).active);
      const navigation = await context.newPage();
      await navigation.goto(`${origin}/`);
      await reach(navigation, "controlled", `${name}: the page never came under the worker`);

      worker = hanging;
      const count = (path) => answered.filter((p) => p === path).length;
      // The update's own requests: the new script, then its install fetching the offline page; then the new worker
      // takes the active slot, so the navigation below meets it "activating" (or, bounded, already "activated").
      const fetched = Promise.all([served("/sw.js", count("/sw.js")), served(OFFLINE_PATH, count(OFFLINE_PATH))]);
      await page.evaluate(async () =>
        (await navigator.serviceWorker.getRegistration()).update().catch(() => undefined),
      );
      assert.deepEqual(await fetched, [true, true], `${name}: the update's requests never came`);
      await reach(page, "promoted", `${name}: the new worker never took the active slot`, previous);

      const started = Date.now();
      const outcome = await navigation.goto(`${origin}/next`, { timeout: ANSWERED_MS }).then(
        () => `answered in ${Date.now() - started} ms`,
        (error) => `STALLED (${error.name} after ${Date.now() - started} ms)`,
      );
      const after = await state(page, previous);
      console.log(JSON.stringify({ engine: name, outcome, after }));
      if (!outcome.startsWith("answered")) failures.push(`${name}: a navigation during the update ${outcome}`);
      else if (!after.replaced || after.active !== "activated" || after.installing || after.waiting)
        failures.push(`${name}: the new worker did not finish activating: ${JSON.stringify(after)}`);
    } finally {
      await late(browser.close(), undefined);
    }
  }
} finally {
  server.closeAllConnections();
  server.close();
}
assert.deepEqual(failures, []);
