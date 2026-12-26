import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

// No page request waits on the service worker without a bound (ADR 0046, "Bounded waits in the service worker"): a
// network answer, a Cache Storage call or a client claim that never settles must end in an answer all the same.

const source = readFileSync(resolve("public/sw.js"), "utf8");
const bound = (name: string) => Number(new RegExp(`const ${name} = ([\\d_]+);`).exec(source)?.[1]?.replaceAll("_", ""));
const NAVIGATION_MS = bound("NAVIGATION_MS");
const CACHE_MS = bound("CACHE_MS");
const CLAIM_MS = bound("CLAIM_MS");
const never = () => new Promise<never>(() => undefined);

type Handler = (event: Record<string, unknown>) => void;
interface Fakes {
  fetcher?: (request: unknown, init?: { signal?: AbortSignal }) => Promise<unknown>;
  caches?: Record<string, unknown>;
  claim?: () => Promise<unknown>;
  registration?: Record<string, unknown>;
}

function load({ fetcher = never, caches = {}, claim = async () => undefined, registration = {} }: Fakes) {
  const handlers: Record<string, Handler> = {};
  const self = {
    addEventListener: (name: string, handler: Handler) => {
      handlers[name] = handler;
    },
    location: { origin: "http://localhost" },
    clients: { claim },
    registration,
    skipWaiting: async () => undefined,
  };
  new Function("self", "caches", "fetch", "Response", source)(self, caches, fetcher, { error: () => "network-error" });
  return handlers;
}

/** The answer a fetch event got, or "pending" while there is none yet. */
function request(
  handlers: Record<string, Handler>,
  url: string,
  { mode = "navigate", page = never() }: { mode?: string; page?: Promise<unknown> } = {},
) {
  let answer: unknown = "pending";
  handlers.fetch?.({
    request: { method: "GET", url, mode },
    preloadResponse: page,
    respondWith: (pending: Promise<unknown>) => {
      pending.then(
        (value) => {
          answer = value;
        },
        () => {
          answer = "rejected";
        },
      );
    },
    waitUntil: () => undefined,
  });
  return () => answer;
}

beforeEach(() => {
  vi.useFakeTimers();
  for (const level of ["info", "warn", "error"] as const) vi.spyOn(console, level).mockImplementation(() => undefined);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

// The slowest first answer measured from a starting `hz ui serve` (ADR 0046, "Bounded waits in the service worker"), and
// the time after which WebKit ended an unanswered page request by itself.
const SLOWEST_START_MS = 2_907;
const WEBKIT_OWN_LIMIT_MS = 18_694;

it("states its bounds: a page request waits out a slow start of hz with margin, and ends before WebKit's own limit", () => {
  // The reasons for the numbers are in sw.js and ADR 0046; here they must exist and keep their order.
  expect(NAVIGATION_MS).toBeGreaterThanOrEqual(5 * SLOWEST_START_MS);
  expect(NAVIGATION_MS).toBeLessThan(WEBKIT_OWN_LIMIT_MS);
  expect(CACHE_MS).toBeGreaterThan(0);
  expect(CLAIM_MS).toBeGreaterThan(0);
  expect(CACHE_MS).toBeLessThan(NAVIGATION_MS);
});

it("shows the offline page when hz takes the connection but never answers a page request", async () => {
  const handlers = load({ caches: { open: async () => ({ match: async () => "offline-page" }) } });
  const answer = request(handlers, "http://localhost/");
  await vi.advanceTimersByTimeAsync(NAVIGATION_MS - 1);
  expect(answer()).toBe("pending");
  await vi.advanceTimersByTimeAsync(1);
  expect(answer()).toBe("offline-page");
  expect(JSON.parse(String(vi.mocked(console.warn).mock.calls[0]?.[0]))).toMatchObject({
    event: "web.shell.offline",
    reason: "timeout",
    error_type: "TimeoutError",
  });
});

it("still serves a slow but healthy hz's page, not the offline page", async () => {
  const page = { ok: true };
  let answerPage: (value: unknown) => void = () => undefined;
  const handlers = load({ caches: { open: async () => ({ match: async () => "offline-page" }) } });
  const answer = request(handlers, "http://localhost/", {
    page: new Promise((resolve) => {
      answerPage = resolve;
    }),
  });
  await vi.advanceTimersByTimeAsync(NAVIGATION_MS - 1_000);
  answerPage(page);
  await vi.advanceTimersByTimeAsync(0);
  expect(answer()).toBe(page);
  await vi.advanceTimersByTimeAsync(10_000);
  expect(answer()).toBe(page);
});

it("serves hz's own error page, not the offline page, when hz answers with an error", async () => {
  const failed = { ok: false, status: 500 };
  const handlers = load({ caches: { open: async () => ({ match: async () => "offline-page" }) } });
  const answer = request(handlers, "http://localhost/", { page: Promise.resolve(failed) });
  await vi.advanceTimersByTimeAsync(0);
  expect(answer()).toBe(failed);
});

it.each([
  ["the browser made no request of its own", Promise.resolve(undefined), "again-page"],
  ["the browser does not know such requests", undefined, "again-page"],
])("never asks for a page itself: when %s, the page asks once more", async (_, page, expected) => {
  const fetcher = vi.fn(never);
  const pages: Record<string, string> = { "/again.html": "again-page", "/offline.html": "offline-page" };
  const handlers = load({ fetcher, caches: { open: async () => ({ match: async (path: string) => pages[path] }) } });
  let answer: Promise<unknown> | undefined;
  handlers.fetch?.({
    request: { method: "GET", url: "http://localhost/", mode: "navigate" },
    preloadResponse: page,
    respondWith: (given: Promise<unknown>) => {
      answer = given;
    },
  });
  expect(await answer).toBe(expected);
  expect(fetcher).not.toHaveBeenCalled();
});

it("ends the navigation with the browser's own error when neither hz nor the cache answers", async () => {
  const handlers = load({ caches: { open: never } });
  const answer = request(handlers, "http://localhost/", { page: Promise.reject(new TypeError("Load failed")) });
  await vi.advanceTimersByTimeAsync(CACHE_MS);
  expect(answer()).toBe("network-error");
});

it("loads a hashed asset from the network when the cache fails", async () => {
  const response = { ok: false, type: "basic" };
  const handlers = load({
    fetcher: async () => response,
    caches: {
      match: async () => {
        throw new DOMException("gone", "UnknownError");
      },
    },
  });
  const answer = request(handlers, "http://localhost/assets/index-abc123.js", { mode: "same-origin" });
  await vi.advanceTimersByTimeAsync(0);
  expect(answer()).toBe(response);
});

it("loads a hashed asset from the network when the cache never answers", async () => {
  const response = { ok: false, type: "basic" };
  const handlers = load({ fetcher: async () => response, caches: { match: never } });
  const answer = request(handlers, "http://localhost/assets/index-abc123.js", { mode: "same-origin" });
  await vi.advanceTimersByTimeAsync(CACHE_MS);
  expect(answer()).toBe(response);
});

/** The promise activation holds page requests on, and whether it has settled. */
function activate(fakes: Fakes) {
  const handlers = load(fakes);
  const held: Promise<unknown>[] = [];
  handlers.activate?.({ waitUntil: (pending: Promise<unknown>) => held.push(pending) });
  let settled = false;
  Promise.all(held).then(() => {
    settled = true;
  });
  return () => settled;
}

it("activates at once while the old builds' caches are still being dropped", async () => {
  const settled = activate({ caches: { keys: never, delete: never } });
  await vi.advanceTimersByTimeAsync(0);
  expect(settled()).toBe(true);
});

it("activates once the claim bound passed when the claim never settles", async () => {
  const settled = activate({ claim: never, caches: { keys: async () => [] } });
  await vi.advanceTimersByTimeAsync(CLAIM_MS - 1);
  expect(settled()).toBe(false);
  await vi.advanceTimersByTimeAsync(1);
  expect(settled()).toBe(true);
});

it("lets the browser ask for pages itself before it activates, and activates all the same when that never settles", async () => {
  const enable = vi.fn(never);
  const settled = activate({ registration: { navigationPreload: { enable } }, caches: { keys: async () => [] } });
  expect(enable).toHaveBeenCalledOnce();
  await vi.advanceTimersByTimeAsync(CLAIM_MS - 1);
  expect(settled()).toBe(false);
  await vi.advanceTimersByTimeAsync(1);
  expect(settled()).toBe(true);
});

it("activates when the browser can't ask by itself", async () => {
  const enable = async () => {
    throw new DOMException("no", "InvalidStateError");
  };
  const settled = activate({ registration: { navigationPreload: { enable } }, caches: { keys: async () => [] } });
  await vi.advanceTimersByTimeAsync(0);
  expect(settled()).toBe(true);
});

/** Fake Cache Storage: each cache by name with the paths it holds. Like the real one, `open` creates a missing cache
 * (empty), so a cache can exist without this build's offline page. Records deletions and refetches of the shell. */
function storage(names: string[], holding: Record<string, string[]> = {}) {
  const deleted: string[] = [];
  const added: string[] = [];
  const stored = new Map(names.map((name) => [name, holding[name] ?? ["/offline.html"]]));
  return {
    deleted,
    added,
    caches: {
      keys: async () => [...stored.keys()],
      delete: async (name: string) => {
        deleted.push(name);
        return stored.delete(name);
      },
      has: async (name: string) => stored.has(name),
      open: async (name: string) => {
        if (!stored.has(name)) stored.set(name, []);
        return {
          addAll: async () => {
            added.push(name);
            stored.set(name, ["/offline.html"]);
          },
          match: async (path: string) => (stored.get(name)?.includes(path) ? `cached ${path}` : undefined),
        };
      },
    },
  };
}

it("drops the other builds' caches after activation, and keeps its own", async () => {
  const kept = storage(["hz-shell-dev", "hz-shell-old", "other-cache"]);
  activate({ caches: kept.caches });
  await vi.advanceTimersByTimeAsync(0);
  expect(kept.deleted).toEqual(["hz-shell-old"]);
  expect(kept.added).toEqual([]);
});

it.each(["installing", "waiting"])("leaves every cache alone while a newer build is %s", async (pending) => {
  const kept = storage(["hz-shell-dev", "hz-shell-newer"]);
  activate({ caches: kept.caches, registration: { [pending]: {} } });
  await vi.advanceTimersByTimeAsync(0);
  expect(kept.deleted).toEqual([]);
});

it("fetches its shell again when an older build's late cleanup deleted it", async () => {
  const kept = storage(["hz-shell-old"]);
  activate({ caches: kept.caches });
  await vi.advanceTimersByTimeAsync(0);
  expect(kept.added).toEqual(["hz-shell-dev"]);
});

it("fetches its shell again when its cache exists but lost the offline page", async () => {
  // A lookup during the update (`kept`) opens, and so creates, an empty cache of this build's name after an older
  // build's late cleanup deleted it: the name alone doesn't prove the shell is there.
  const kept = storage(["hz-shell-dev"], { "hz-shell-dev": [] });
  activate({ caches: kept.caches });
  await vi.advanceTimersByTimeAsync(0);
  expect(kept.added).toEqual(["hz-shell-dev"]);
});
