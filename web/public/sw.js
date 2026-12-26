// The web app's service worker (ADR 0046): it shows notifications, opens the app at a notice when one is clicked, and
// answers with a small offline page that reloads itself once hz is back when `hz ui serve` isn't running. It never caches API data and never talks to another origin.
// BUILD is stamped by the web build (src/pwa/shellBuild.ts) with a hash of the built app, so every build is a new
// worker: the browser installs it, it keeps the shell files of that build under a cache of its own name and drops
// every other build's cache. A constant name kept one build's offline page and retry script for good: the worker's
// bytes did not change, so no later build ever installed. `make web-dev` serves this file unstamped.
const BUILD = "dev";
const SHELL = `hz-shell-${BUILD}`;
const OFFLINE = "/offline.html";
const AGAIN = "/again.html";
const PRECACHED = ["/manifest.webmanifest", "/favicon.svg", "/icons/icon-192.png", "/boot-retry.js"];
// No page request waits on this worker without a bound (ADR 0046, "Bounded waits in the service worker").
// NAVIGATION_MS: how long a page request waits for hz before the offline page, which reloads itself once hz answers.
// Measured on the Mac mini under load (8 rounds): `hz ui serve` answered its first request 0.9-2.9 s after
// it was started, and a stopped server's replacement 1.6-2.6 s after the stop. 15 s is five times the slowest, and stays
// under the 18.7 s after which WebKit gave up on an unanswered page request by itself.
const NAVIGATION_MS = 15_000;
// CACHE_MS: a Cache Storage call answers in milliseconds; one that hasn't in 3 s is treated as a miss.
const CACHE_MS = 3_000;
// CLAIM_MS: the longest activation holds page requests (they wait while a worker is "activating"): for the claim, and
// for the switch that lets the browser's own page request through.
const CLAIM_MS = 3_000;

/** One structured event (ADR 0138 names and fields) on the worker's console; logging never fails the worker. */
function log(event, fields, level = "info") {
  try {
    console[level](JSON.stringify({ event, version: BUILD, ...fields }));
  } catch {
    // no console: nothing to tell
  }
}

/** `work`, or what `fallback()` gives (or throws) once `ms` passed without an answer: a promise from the network or the
 * browser's storage that never settles must not hold what waits on it. */
function within(ms, work, fallback) {
  let timer;
  const late = new Promise((resolve, reject) => {
    timer = setTimeout(() => {
      try {
        resolve(fallback());
      } catch (error) {
        reject(error);
      }
    }, ms);
  });
  return Promise.race([Promise.resolve(work), late]).finally(() => clearTimeout(timer));
}

/** A step of the worker's life: a start event, then one outcome event with its duration; a failure is re-thrown. */
function step(event, work) {
  const started = Date.now();
  log(event, { operation: "web.shell", phase: "start" });
  return work().then(
    (fields) => {
      log(event, { operation: "web.shell", phase: "end", outcome: "ok", duration_ms: Date.now() - started, ...fields });
    },
    (error) => {
      log(
        event,
        {
          operation: "web.shell",
          phase: "end",
          outcome: "error",
          duration_ms: Date.now() - started,
          error_type: error?.name ?? typeof error,
          error: String(error?.message ?? error),
        },
        "error",
      );
      throw error;
    },
  );
}

/** This build's shell files, fetched past the HTTP cache (`reload`): a copy the browser kept from an older build is
 * not this build's file. */
function precache() {
  const fresh = [OFFLINE, AGAIN, ...PRECACHED].map(
    (path) => new Request(new URL(path, self.location.origin), { cache: "reload" }),
  );
  return caches
    .open(SHELL)
    .then((cache) => cache.addAll(fresh))
    .then(() => ({ step: "precache", count: fresh.length }));
}

self.addEventListener("install", (event) => {
  event.waitUntil(step("web.shell.install", precache).then(() => self.skipWaiting()));
});

// While this worker is "activating", every page request of the origin waits for it to become "activated" (Service
// Workers, Handle Fetch). So activation holds on nothing but a bounded claim: the old builds' caches go afterwards,
// best effort, and a Cache Storage call that never settles can't hold a navigation. A worker stopped before the drop
// finished leaves those caches to the next build's activation.
self.addEventListener("activate", (event) => {
  event.waitUntil(
    Promise.all([
      within(CLAIM_MS, self.clients.claim(), () => {
        log(
          "web.shell.activate",
          { operation: "web.shell", step: "claim", outcome: "skipped", reason: "timeout" },
          "warn",
        );
      }),
      askAsTheBrowser(),
    ]).then(() => {
      dropStale()
        .then(keepOwnShell)
        .catch(() => undefined);
    }),
  );
});

/** From here on the browser sends each page request itself, with its own headers (navigation preload), and this worker
 * hands on the answer. Bounded and best effort: `navigate` knows what to do without it. */
function askAsTheBrowser() {
  const skipped = (reason) =>
    log("web.shell.activate", { operation: "web.shell", step: "preload", outcome: "skipped", reason }, "warn");
  return within(CLAIM_MS, self.registration?.navigationPreload?.enable(), () => skipped("timeout")).catch((error) =>
    skipped(error?.name ?? typeof error),
  );
}

/** A newer build already installing or waiting: its cache is not stale, and it drops this build's cache itself. */
function newerBuildPending() {
  return Boolean(self.registration?.installing || self.registration?.waiting);
}

/** Every other build's shell cache, deleted; no other cache of this origin is touched, and nothing while a newer build
 * is on its way (its cache would look like any other build's). */
function dropStale() {
  return step("web.shell.activate", () =>
    caches.keys().then((names) => {
      const stale = newerBuildPending() ? [] : names.filter((name) => name.startsWith("hz-shell-") && name !== SHELL);
      return Promise.all(stale.map((name) => caches.delete(name))).then(() => ({
        step: "drop-stale",
        count: stale.length,
      }));
    }),
  );
}

/** This build's shell, fetched again when an older build's late cleanup deleted it while this build installed. Checked
 * by its offline page, not the cache's name: a lookup in between (`kept`) opens, and so creates, an empty cache. */
function keepOwnShell() {
  return kept(OFFLINE).then((present) => (present ? undefined : step("web.shell.activate", precache)));
}

/** This build's copy only: `caches.match` searches every cache, and an older build's may still be there. Bounded: a
 * Cache Storage that never answers counts as a miss. */
function kept(...lookup) {
  return within(
    CACHE_MS,
    caches.open(SHELL).then((cache) => cache.match(...lookup)),
    () => undefined,
  );
}

/** The answer to a page request that hz did not answer in time: this build's offline page (it reloads itself once hz
 * answers), logged with why. With no offline page at hand, the browser's own network error ends the navigation: a
 * page request never waits on an unanswered respondWith. */
async function offlinePage(error) {
  log(
    "web.shell.offline",
    {
      operation: "web.shell",
      step: "navigate",
      outcome: "skipped",
      reason: error?.name === "TimeoutError" ? "timeout" : "network",
      error_type: error?.name,
    },
    "warn",
  );
  return (await kept(OFFLINE).catch(() => undefined)) || Response.error();
}

/** A page request: what hz answered the browser, or the offline page once the network failed or took longer than the
 * bound. The worker never asks for a page itself: hz decides by the browser's own headers, and a request made here would
 * carry this worker's. Without the browser's answer the page asks once more, past the worker (again.html). */
function navigate(event) {
  return within(NAVIGATION_MS, event.preloadResponse, () => {
    throw new DOMException(`hz did not answer a page request in ${NAVIGATION_MS} ms`, "TimeoutError");
  })
    .then(async (answer) => answer ?? (await kept(AGAIN).catch(() => undefined)) ?? Response.error())
    .catch(offlinePage);
}

// Keeping a copy is best effort: a full or unavailable cache must never fail the response being served.
function remember(request, response) {
  return caches
    .open(SHELL)
    .then((cache) => cache.put(request, response))
    .catch(() => undefined);
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (
    event.request.method !== "GET" ||
    url.origin !== self.location.origin ||
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/auth/")
  ) {
    return; // API data and OAuth redirects always go straight to the network.
  }
  if (url.searchParams.has("hz-probe")) {
    return; // the offline page asking whether hz is back, or again.html for a page: hz's own answer to the browser
  }
  if (event.request.mode === "navigate") {
    // The page from the network, so it is always current. When hz isn't running, the offline page: it reloads itself
    // once hz answers. The app's old page is not kept: it could not start without hz, and went stale (an old version,
    // a missing icon, old guidance).
    event.respondWith(navigate(event));
    return;
  }
  if (PRECACHED.includes(url.pathname)) {
    // The installed shell's own files: current from the network, the cached copy (whatever its `?v=`) when hz is down.
    event.respondWith(fetch(event.request).catch(() => kept(event.request, { ignoreSearch: true })));
    return;
  }
  if (url.pathname.startsWith("/assets/")) {
    // Hashed file names: a cached copy is the same file. A cache that fails or doesn't answer in time is a miss: the network.
    event.respondWith(
      within(CACHE_MS, caches.match(event.request), () => undefined)
        .catch(() => undefined)
        .then(
          (cached) =>
            cached ||
            fetch(event.request).then((response) => {
              if (response.ok && response.type === "basic") {
                const copy = response.clone();
                event.waitUntil(remember(event.request, copy));
              }
              return response;
            }),
        ),
    );
  }
});

/** A path of this app, or `/`: resolved first, then compared, so no spelling can leave this origin. */
function appPath(path) {
  if (typeof path !== "string" || !path.startsWith("/")) return "/";
  try {
    const url = new URL(path, self.location.origin);
    return url.origin === self.location.origin ? `${url.pathname}${url.search}${url.hash}` : "/";
  } catch {
    return "/";
  }
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL(appPath(event.notification.data?.path), self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      const open = windows.find((client) => new URL(client.url).origin === self.location.origin);
      if (open) {
        open.postMessage({ type: "hz:navigate", path: appPath(event.notification.data?.path) });
        return open.focus();
      }
      return self.clients.openWindow(target);
    }),
  );
});
