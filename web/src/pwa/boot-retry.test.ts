import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { beforeAll, describe, expect, it, vi } from "vitest";

type Api = {
  delayFor: (attempt: number) => number;
  statusFor: (attempt: number, delay: number) => string;
  guidanceFor: (hostname: string) => string;
  probe: (fetcher: unknown, now?: () => number) => Promise<boolean>;
  mayReload: (storage: Pick<Storage, "getItem" | "setItem">, now?: number) => boolean;
  retry: (options: Record<string, unknown>) => { stop: () => void; now: () => void };
  onlyOpens: (location: Location, history: History) => void;
  again: (location: Location) => void;
  tidy: (location: Location, history: History) => void;
  start: (mode: string) => { stop: () => void };
};
let api: Api;

beforeAll(async () => {
  // A classic script: run it as the browser would, in this page.
  new Function(readFileSync(resolve("public/boot-retry.js"), "utf8"))();
  api = (globalThis as unknown as { hzBootRetry: Api }).hzBootRetry;
});

describe("boot-retry", () => {
  it("backs off exponentially to a bound", () => {
    expect([1, 2, 3, 4, 5, 6, 7, 50].map(api.delayFor)).toEqual([1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  });

  it("says what is happening in words that carry no version", () => {
    expect(api.statusFor(2, 2000)).toBe("Next try in 2s");
    expect(api.statusFor(1, 1000)).toBe("Next try in 1s");
    expect(api.statusFor(3, 4000)).not.toMatch(/v\d|0\.\d+\.\d+/);
  });

  it("offers a terminal command only for known local loopback", () => {
    expect(api.guidanceFor("localhost")).toContain("hz ui serve");
    expect(api.guidanceFor("[::1]")).toContain("hz ui serve");
    expect(api.guidanceFor("remote.tailnet.ts.net")).toContain("Tailscale");
    expect(api.guidanceFor("127.0.0.1.evil")).not.toContain("hz ui serve");
  });

  it("does not overlap manual and scheduled attempts while a probe is pending", async () => {
    let resolve: (value: boolean) => void = () => undefined;
    const ask = vi.fn(
      () =>
        new Promise<boolean>((done) => {
          resolve = done;
        }),
    );
    const said: string[] = [];
    const checking: boolean[] = [];
    const running = api.retry({
      probe: ask,
      say: (text: string) => said.push(text),
      checking: (value: boolean) => checking.push(value),
      reload: () => undefined,
    });
    running.now();
    running.now();
    expect(ask).toHaveBeenCalledTimes(1);
    expect(said.at(-1)).toBe("Checking connection…");
    resolve(false);
    await Promise.resolve();
    expect(said.at(-1)).toBe("Next try in 1s");
    expect(checking).toEqual([true, false]);
    running.stop();
  });

  it("counts only a manifest as hz answering, not the app's page or an error", async () => {
    const answer = (ok: boolean, type: string) => async () => ({
      ok,
      headers: { get: () => type },
    });
    expect(await api.probe(answer(true, "application/manifest+json"))).toBe(true);
    expect(await api.probe(answer(true, "text/html"))).toBe(false);
    expect(await api.probe(answer(false, "application/manifest+json"))).toBe(false);
    expect(
      await api.probe(async () => {
        throw new TypeError("Failed to fetch");
      }),
    ).toBe(false);
  });

  it("asks past the service worker with a fresh, uncached request", async () => {
    const fetcher = vi.fn(async () => ({ ok: true, headers: { get: () => "application/manifest+json" } }));
    await api.probe(fetcher, () => 42);
    expect(fetcher).toHaveBeenCalledWith(
      "/manifest.webmanifest?hz-probe=42",
      expect.objectContaining({ cache: "no-store", credentials: "omit" }),
    );
  });

  it("retries with growing waits while hz is down and reloads the moment it answers", async () => {
    const answers = [false, false, false, true];
    const waits: number[] = [];
    const said: string[] = [];
    const reload = vi.fn();
    let pending: (() => Promise<void>) | undefined;
    api.retry({
      probe: async () => answers.shift(),
      say: (text: string) => said.push(text),
      reload,
      schedule: (step: () => Promise<void>, delay: number) => {
        pending = step;
        waits.push(delay);
        return 1;
      },
      cancel: () => undefined,
    });
    for (let i = 0; i < 4; i++) {
      await vi.waitFor(() => expect(pending ?? reload.mock.calls.length).toBeTruthy());
      const step = pending;
      pending = undefined;
      if (step) await step();
    }
    expect(waits).toEqual([1000, 2000, 4000]);
    expect(said.at(-1)).toBe("hz answered. Opening…");
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("stops retrying when told to", async () => {
    const ask = vi.fn(async () => false);
    let step: (() => Promise<void>) | undefined;
    const running = api.retry({
      probe: ask,
      say: () => undefined,
      reload: () => undefined,
      schedule: (next: () => Promise<void>) => {
        step = next;
        return 1;
      },
      cancel: () => undefined,
    });
    await vi.waitFor(() => expect(step).toBeDefined());
    running.stop();
    await step?.();
    expect(ask).toHaveBeenCalledTimes(1);
  });

  it("allows only a few reloads in a row so a page that stays broken cannot loop", () => {
    const kept = new Map<string, string>();
    const storage = {
      getItem: (k: string) => kept.get(k) ?? null,
      setItem: (k: string, v: string) => void kept.set(k, v),
    };
    const now = 1_000_000;
    expect([0, 1, 2, 3].map((i) => api.mayReload(storage, now + i))).toEqual([true, true, true, false]);
    expect(api.mayReload(storage, now + 10 * 60_000)).toBe(true);
  });

  it("loads the page once more without words to send, and keeps the rest of the address", () => {
    const opened = (hash: string) => {
      window.history.replaceState(null, "", `/heinzel?a=1${hash}`);
      api.onlyOpens(window.location, window.history);
      return window.location.search + window.location.hash;
    };
    expect(opened("#chat=helmi&text=Hello%20there")).toBe("?a=1#chat=helmi");
    expect(opened("#text=Hello")).toBe("?a=1");
    expect(opened("#token=abc")).toBe("?a=1#token=abc");
    expect(opened("")).toBe("?a=1");
    window.history.replaceState(null, "", "/");
  });

  it("asks for the page once more past the worker, only once, and the app tidies the address", () => {
    const asked: string[] = [];
    const at = (href: string) => ({ href, replace: (next: string) => asked.push(next) }) as unknown as Location;
    api.again(at("http://localhost/heinzel?a=1#chat=helmi"));
    expect(asked.splice(0)).toEqual(["http://localhost/heinzel?a=1&hz-probe=1#chat=helmi"]);
    api.again(at("http://localhost/heinzel?hz-probe=1"));
    expect(asked).toEqual([]); // the page's own link is left
    window.history.replaceState(null, "", "/heinzel?a=1&hz-probe=1#chat=helmi");
    api.tidy(window.location, window.history);
    expect(window.location.pathname + window.location.search + window.location.hash).toBe("/heinzel?a=1#chat=helmi");
    window.history.replaceState(null, "", "/");
    const page = readFileSync(resolve("public/again.html"), "utf8");
    expect(page).toContain('src="/boot-retry.js" data-mode="again"');
    expect(page).toContain('<a href="/?hz-probe=1">Open Heinzelmännchen</a>');
    expect(page).not.toMatch(/<script>[^<]/);
  });

  it("ships an offline page with an accessible status line, no version and the current command", () => {
    const page = readFileSync(resolve("public/offline.html"), "utf8");
    expect(page).toMatch(/id="boot-status" role="status" aria-live="polite"/);
    expect(page).toContain('id="boot-retry"');
    expect(page).not.toContain("hz ui serve");
    expect(page).not.toMatch(/v?\d+\.\d+\.\d+/);
    expect(page).not.toMatch(/<script>[^<]/); // no inline script: the CSP admits only the splash's, by hash
    expect(page).toContain('src="/boot-retry.js"');
  });

  it("drives the cached offline page with actual browser hints, probe state and retry control", async () => {
    const page = readFileSync(resolve("public/offline.html"), "utf8");
    document.body.innerHTML = new DOMParser().parseFromString(page, "text/html").body.innerHTML;
    const online = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    let finish: (response: Response) => void = () => undefined;
    const fetcher = vi.spyOn(globalThis, "fetch").mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    const running = api.start("offline");
    expect(document.getElementById("boot-hint")).toHaveTextContent("browser reports that this device is offline");
    expect(document.getElementById("boot-status")).toHaveTextContent("Checking connection…");
    expect(document.getElementById("boot-retry")).toBeDisabled();
    finish(new Response("", { status: 503 }));
    await vi.waitFor(() => expect(document.getElementById("boot-status")).toHaveTextContent("Next try in 1s"));
    expect(document.getElementById("boot-retry")).not.toBeDisabled();
    online.mockReturnValue(true);
    window.dispatchEvent(new Event("online"));
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(document.getElementById("boot-status")).toHaveTextContent("Checking connection…");
    running.stop();
    finish(new Response("", { status: 503 }));
    fetcher.mockRestore();
    online.mockRestore();
    document.body.innerHTML = "";
  });
});

describe("the app's watch mode", () => {
  it("adds no script to index.html: its scripts are the frontend identity a verified update checks", () => {
    // `hz` describes the installed build by the HTML's script and stylesheet paths, all of them hashed /assets/ files
    // (heads/web/_updates.py); a public classic script there leaves the update with no verifiable frontend.
    const html = readFileSync(resolve("index.html"), "utf8");
    const sources = [...html.matchAll(/<script\b([^>]*)\bsrc="([^"]+)"/g)];
    expect(sources.map(([, , src]) => src)).toEqual(["/src/main.tsx"]);
    expect(sources.every(([, attributes]) => attributes?.includes('type="module"'))).toBe(true);
    expect(readFileSync(resolve("src/main.tsx"), "utf8")).toContain('hzBootRetry?.start("watch")');
  });
});
