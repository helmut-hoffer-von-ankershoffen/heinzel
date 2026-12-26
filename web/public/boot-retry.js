// Keeps a page that cannot reach hz from staying on a dead splash (ADR 0046). A classic script of this origin, so the
// CSP admits it and it runs even when the app's own bundle failed to load. Three modes, set by `data-mode`:
//   offline: /offline.html, the service worker's answer while hz is down; it reloads the page once hz answers.
//   watch:   started by the app's bundle (main.tsx); if the app has not mounted after WATCH_MS it behaves like the
//            offline page. index.html carries no <script> for it: its scripts are the verified frontend identity.
//   again:   /again.html, the answer to a page request that did not come from the browser itself, such as one a worker
//            of an older build made: it asks for the page once more, past that worker. The app then brings its own.
// The probe is the unauthenticated manifest, fetched past the service worker (`hz-probe`), so a cached copy never
// counts as hz being back. Retries back off exponentially to a bound and never stop: a window left open for hours
// still finds hz when it returns.
(() => {
  const BASE_MS = 1_000;
  const MAX_MS = 30_000;
  const WATCH_MS = 15_000;
  const PROBE_TIMEOUT_MS = 5_000;
  const RELOAD_KEY = "hz.boot-reloads";
  const RELOAD_WINDOW_MS = 5 * 60_000;
  const RELOAD_LIMIT = 3;
  const PAST = "hz-probe";

  /** Wait after the `attempt`th failed probe (1 is the first): 1 s, 2 s, 4 s, ... up to 30 s. */
  function delayFor(attempt) {
    return Math.min(MAX_MS, BASE_MS * 2 ** Math.max(0, attempt - 1));
  }

  /** The words for the status line; nothing in them is version- or command-specific beyond the current command. */
  function statusFor(_attempt, delay) {
    return `Next try in ${Math.ceil(delay / 1000)}s`;
  }

  function guidanceFor(hostname) {
    return ["localhost", "127.0.0.1", "[::1]", "::1"].includes(hostname.toLowerCase())
      ? "Check this computer's connection. If needed, run hz ui serve in a terminal."
      : "Check this device's connection and your remote network or Tailscale connection.";
  }

  /** Whether hz answered: the manifest, not the app's page that every unknown path gets. */
  async function probe(fetcher = globalThis.fetch, now = Date.now) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
    try {
      const response = await fetcher(`/manifest.webmanifest?hz-probe=${now()}`, {
        cache: "no-store",
        credentials: "omit",
        signal: controller.signal,
      });
      return response.ok && (response.headers.get("content-type") ?? "").includes("manifest");
    } catch {
      return false;
    } finally {
      clearTimeout(timer);
    }
  }

  /** Whether another reload is allowed: a page that reloads into the same dead state must not loop. */
  function mayReload(storage, now = Date.now()) {
    try {
      const recent = JSON.parse(storage.getItem(RELOAD_KEY) ?? "[]").filter((at) => now - at < RELOAD_WINDOW_MS);
      if (recent.length >= RELOAD_LIMIT) return false;
      storage.setItem(RELOAD_KEY, JSON.stringify([...recent, now]));
      return true;
    } catch {
      return true; // no storage: reloading once hz answers is still right
    }
  }

  /**
   * Probe until hz answers, then `reload`. `say` receives the status line; `schedule` is setTimeout, replaceable.
   * Returns a stop function.
   */
  function retry({ probe: ask, say, reload, schedule = setTimeout, cancel = clearTimeout, checking = () => {} }) {
    let attempt = 0;
    let timer;
    let stopped = false;
    let busy = false;
    let ticker;
    const clear = () => {
      cancel(timer);
      clearInterval(ticker);
    };
    const step = async () => {
      if (stopped || busy) return;
      clear();
      busy = true;
      checking(true);
      say("Checking connection…");
      const up = await ask();
      busy = false;
      checking(false);
      if (stopped) return;
      if (up) {
        say("hz answered. Opening…");
        reload();
        return;
      }
      attempt += 1;
      const delay = delayFor(attempt);
      const due = Date.now() + delay;
      const update = () => say(statusFor(attempt, Math.max(0, due - Date.now())));
      update();
      ticker = setInterval(update, 250);
      timer = schedule(step, delay);
    };
    const now = () => {
      if (!busy) void step();
    };
    void step();
    return {
      stop: () => {
        stopped = true;
        clear();
      },
      now,
    };
  }

  /** The address without words to send: a page that loads itself once more only opens, it does nothing. */
  function onlyOpens(location, history) {
    const rest = new URLSearchParams(location.hash.replace(/^#/, ""));
    if (!rest.has("text")) return;
    rest.delete("text");
    history.replaceState(history.state, "", `${location.pathname}${location.search}${rest.size ? `#${rest}` : ""}`);
  }

  /** Ask for this page past the worker (`hz-probe`), so that the request is the browser's own; once, never in a loop. */
  function again(location) {
    const next = new URL(location.href);
    if (next.searchParams.has(PAST)) return; // asked so already: the page's own link is left
    next.searchParams.set(PAST, "1");
    location.replace(next.href);
  }

  /** The address without the mark of `again`, once the app is there. */
  function tidy(location, history) {
    const now = new URL(location.href);
    if (!now.searchParams.has(PAST)) return;
    now.searchParams.delete(PAST);
    history.replaceState(history.state, "", `${now.pathname}${now.search}${now.hash}`);
  }

  function start(mode) {
    if (mode !== "watch") onlyOpens(globalThis.location, globalThis.history);
    if (mode === "again") return again(globalThis.location);
    const status = document.getElementById("boot-status") ?? document.getElementById("splash-line");
    const hint = document.getElementById("boot-hint");
    const guidance = document.getElementById("boot-guidance");
    const button = document.getElementById("boot-retry");
    const say = (text) => {
      if (status) status.textContent = text;
    };
    const reload = () => {
      if (mode === "watch" && !mayReload(globalThis.sessionStorage)) return;
      globalThis.location.reload();
    };
    const engage = () => {
      // Whatever version the last start showed is not the version that will answer.
      const version = document.getElementById("splash-version");
      if (version) version.textContent = "";
      const showHint = () => {
        if (hint)
          hint.textContent =
            navigator.onLine === false
              ? "Your browser reports that this device is offline."
              : "This page could not reach its server.";
      };
      if (guidance) guidance.textContent = guidanceFor(globalThis.location.hostname);
      showHint();
      const running = retry({
        probe,
        say,
        reload,
        checking: (value) => {
          if (button) button.disabled = value;
        },
      });
      button?.addEventListener("click", running.now);
      globalThis.addEventListener("offline", showHint);
      for (const [target, name] of [
        [globalThis, "online"],
        [globalThis, "focus"],
        [document, "visibilitychange"],
      ]) {
        target.addEventListener(name, () => {
          showHint();
          if (name !== "visibilitychange" || document.visibilityState === "visible") running.now();
        });
      }
      // A new worker took over: the page it serves may be newer than this one.
      navigator.serviceWorker?.addEventListener("controllerchange", running.now);
      return running;
    };
    if (mode === "offline") {
      return engage();
    }
    setTimeout(() => {
      const root = document.getElementById("root");
      if (root && root.childElementCount === 0) engage();
    }, WATCH_MS);
  }

  const api = { delayFor, statusFor, guidanceFor, probe, mayReload, retry, onlyOpens, again, tidy, start };
  globalThis.hzBootRetry = api;
  const mode = document.currentScript?.dataset.mode;
  if (!mode) tidy(globalThis.location, globalThis.history); // within the app's bundle
  if (mode === "offline" || mode === "watch" || mode === "again") start(mode);
})();
