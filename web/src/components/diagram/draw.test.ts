import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Look } from "./look";

type Said = { data: { id: number; began?: boolean; done?: object } };
class FakeWorker {
  static all: FakeWorker[] = [];
  asked: { id: number; text: string }[] = [];
  ended = false;
  onmessage: ((event: Said) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor() {
    FakeWorker.all.push(this);
  }
  postMessage(ask: { id: number; text: string }) {
    this.asked.push(ask);
  }
  terminate() {
    this.ended = true;
  }
  say(said: { began?: boolean; done?: object }) {
    this.onmessage?.({ data: { id: this.asked.at(-1)?.id ?? 0, ...said } });
  }
}

let draw: typeof import("./draw");
const ask = (text: string) => ({ text, width: 400, look: { ground: "#fff" } as unknown as Look });
const turn = () => vi.advanceTimersByTimeAsync(0);
const worker = () => FakeWorker.all.at(-1) as FakeWorker;

beforeEach(async () => {
  vi.useFakeTimers();
  vi.resetModules();
  FakeWorker.all = [];
  vi.stubGlobal("Worker", FakeWorker);
  draw = await import("./draw");
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("draws one after the other, each only once", async () => {
  const [one, same, two] = [draw.draw(ask("a")), draw.draw(ask("a")), draw.draw(ask("b"))];
  await turn();
  expect(worker().asked.map(({ text }) => text)).toEqual(["a"]);
  worker().say({ done: { svg: "A" } });
  expect(await one).toEqual({ svg: "A" });
  expect(await same).toEqual({ svg: "A" });
  await turn();
  worker().say({ done: { why: "wrong" } });
  expect(await two).toEqual({ why: "wrong" });
  expect(await draw.draw(ask("b"))).toEqual({ why: "wrong" });
  expect(worker().asked).toHaveLength(2);
  expect(FakeWorker.all).toHaveLength(1);
});

it("ends the worker of a diagram that takes too long, and the next one is drawn by a new one", async () => {
  const evil = draw.draw(ask("evil"));
  const next = draw.draw(ask("next"));
  await turn();
  const first = worker();
  await vi.advanceTimersByTimeAsync(draw.DRAW_MS + 1); // a slow line is not a slow diagram
  expect(first.ended).toBe(false);
  first.say({ began: true });
  await vi.advanceTimersByTimeAsync(draw.DRAW_MS + 1);
  expect(first.ended).toBe(true);
  expect(await evil).toEqual({ why: "slow" });
  await turn();
  expect(worker()).not.toBe(first);
  worker().say({ done: { svg: "N" } });
  expect(await next).toEqual({ svg: "N" });
});

it("asks again for what could not be fetched, and lets an idle worker go", async () => {
  const lost = draw.draw(ask("a"));
  await turn();
  worker().onerror?.();
  expect(await lost).toEqual({ why: "none" });
  const again = draw.draw(ask("a"));
  await turn();
  expect(FakeWorker.all).toHaveLength(2);
  worker().say({ done: { svg: "A" } });
  await again;
  await vi.advanceTimersByTimeAsync(120_000);
  expect(worker().ended).toBe(true);
});
