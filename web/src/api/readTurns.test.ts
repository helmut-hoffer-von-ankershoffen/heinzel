// A slow line: only a few reads go at a time, a press goes at once, and one read that is slow by itself holds nobody up.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "./client";
import { readInTurn } from "./readTurns";

type Going = { path: string; method: string; answer: () => void };
let going: Going[];
let most: number;

beforeEach(() => {
  going = [];
  most = 0;
  vi.stubGlobal("fetch", (request: Request) => {
    const { pathname: path } = new URL(request.url);
    return new Promise<Response>((done) => {
      const one = {
        path,
        method: request.method,
        answer: () => {
          going.splice(going.indexOf(one), 1);
          done(new Response("{}", { headers: { "Content-Type": "application/json" } }));
        },
      };
      going.push(one);
      most = Math.max(most, going.filter(({ method }) => method === "GET").length);
    });
  });
});
afterEach(async () => {
  for (let left = 0; left < 60; left += 1) {
    for (const one of [...going]) one.answer();
    await soon();
  }
  vi.unstubAllGlobals();
});
const soon = (ms = 0) => new Promise((done) => setTimeout(done, ms));
const read = (path: string, signal?: AbortSignal) =>
  readInTurn(new Request(`${window.location.origin}${path}`, { signal }));

it("lets three reads go at a time and a press at once", async () => {
  const all = Array.from({ length: 12 }, (_, each) => read(`/api/some/${each}`));
  await soon();
  expect(going.map(({ path }) => path)).toEqual(["/api/some/0", "/api/some/1", "/api/some/2"]);
  void api.POST("/heinzel/retire", { body: {} as never });
  await soon();
  expect(going.at(-1)).toMatchObject({ method: "POST", path: "/api/heinzel/retire" });
  going.at(-1)?.answer();
  while (going.length) {
    going[0]?.answer();
    await soon();
  }
  await Promise.all(all);
  expect(most).toBe(3);
});

it("reads the conversation before what stands around it", async () => {
  const all = ["/api/a", "/api/b", "/api/c", "/api/org/calendar", "/api/heinzel/changes"].map((path) => read(path));
  await soon();
  going[0]?.answer();
  await soon();
  expect(going.at(-1)?.path).toBe("/api/heinzel/changes");
  for (let each = 0; each < 4; each += 1) {
    going[0]?.answer();
    await soon();
  }
  await Promise.all(all);
});

it.each([
  "/api/system/ui/navigation",
  "/api/system/ui/views",
  "/api/system/config/show",
  "/api/org/show",
  "/api/system/expert",
])("reads the menu and the name in it before the rest: %s", async (menu) => {
  const all = ["/api/a", "/api/b", "/api/c", "/api/heinzel/usage", "/api/org/calendar", menu].map((path) => read(path));
  await soon();
  going[0]?.answer();
  await soon();
  expect(going.at(-1)?.path).toBe(menu);
  while (going.length) {
    going[0]?.answer();
    await soon();
  }
  await Promise.all(all);
});

it("never sends a read that was given up while it waited", async () => {
  const held = ["/api/a", "/api/b", "/api/c"].map((path) => read(path));
  const stop = new AbortController();
  const waits = read("/api/d", stop.signal);
  stop.abort();
  await expect(waits).rejects.toMatchObject({ name: "AbortError" });
  while (going.length) {
    going[0]?.answer();
    await soon();
  }
  await Promise.all(held);
  expect(most).toBe(3);
});

it("passes the turn of a read that is slow by itself on", async () => {
  const slow = ["/api/a", "/api/b", "/api/c"].map((path) => read(path));
  const other = read("/api/d");
  await soon(20);
  expect(going).toHaveLength(3);
  await vi.waitFor(() => expect(going.at(-1)?.path).toBe("/api/d"), { timeout: 2500 });
  while (going.length) {
    going[0]?.answer();
    await soon();
  }
  await Promise.all([...slow, other]);
});

/** The turns that the windows of a browser share: one holder of each name, the others in line. */
class Lanes {
  private lines = new Map<string, (() => void)[]>();
  async request(name: string, { ifAvailable, signal }: LockOptions, run: (lock: object | null) => Promise<void>) {
    const line = this.lines.get(name);
    if (line && ifAvailable) return run(null);
    if (line)
      await new Promise<void>((go, no) => {
        line.push(go);
        signal?.addEventListener("abort", () => {
          line.splice(line.indexOf(go), 1);
          no(signal.reason);
        });
      });
    else this.lines.set(name, []);
    await run({});
    const after = this.lines.get(name)?.shift();
    if (after) after();
    else this.lines.delete(name);
  }
}

it("lets what the person looks at go first when the windows have taken every turn", async () => {
  const locks = new Lanes();
  vi.stubGlobal("navigator", { ...navigator, locks });
  const others: (() => void)[] = [];
  for (const lane of [0, 1, 2])
    void locks.request(`hz.read.${lane}`, {}, () => new Promise<void>((letGo) => others.push(letGo)));
  await soon();
  const all = ["/api/a", "/api/b", "/api/c", "/api/d", "/api/heinzel/changes"].map((path) => read(path));
  await soon(120);
  expect(going).toHaveLength(0);
  others[1]?.();
  await soon(120);
  expect(going.map(({ path }) => path)).toEqual(["/api/heinzel/changes"]);
  for (const letGo of others) letGo();
  await vi.waitFor(async () => {
    going[0]?.answer();
    await soon();
    expect(await Promise.race([Promise.all(all).then(() => "all"), soon().then(() => "")])).toBe("all");
  });
  expect(most).toBeLessThanOrEqual(3);
});
