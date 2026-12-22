import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { stayAtEnd } from "./stayAtEnd";

let resized = () => {};
beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
});
afterEach(() => vi.unstubAllGlobals());

/** A conversation in a list of the given height; the browser clamps its scroll position. */
function conversation(height: number, scrollTop: number, content = 1000) {
  const list = document.createElement("div");
  const end = document.createElement("div");
  let top = scrollTop;
  const view = { height, width: 300, content };
  Object.defineProperty(list, "clientHeight", { get: () => view.height });
  Object.defineProperty(list, "clientWidth", { get: () => view.width });
  Object.defineProperty(list, "scrollTop", {
    get: () => Math.min(top, view.content - view.height),
    set: (value: number) => {
      top = Math.max(0, Math.min(value, view.content - view.height));
    },
  });
  list.getBoundingClientRect = () => new DOMRect(0, 0, 300, view.height);
  end.getBoundingClientRect = () => new DOMRect(0, view.content - 12 - list.scrollTop, 300, 0);
  return { list, end, view };
}

it("keeps the newest message shown while the keyboard opens and closes", () => {
  const { list, end, view } = conversation(500, 500);
  stayAtEnd(list, end);
  view.height = 300;
  list.dispatchEvent(new Event("scroll")); // an earlier scroll, reported late
  resized();
  expect(list.scrollTop).toBe(700);
  view.height = 500;
  resized();
  expect(list.scrollTop).toBe(500);
});

it("leaves someone who scrolled up where they are, also through a hidden panel", () => {
  const { list, end, view } = conversation(500, 500);
  stayAtEnd(list, end);
  list.scrollTop = 200;
  list.dispatchEvent(new Event("scroll"));
  for (const height of [300, 0, 300, 500]) {
    view.height = height;
    resized();
  }
  expect(list.scrollTop).toBe(200);
});

it("keeps the lines shown while an answer grows below and the keyboard opens in steps", () => {
  const { list, end, view } = conversation(500, 500);
  stayAtEnd(list, end);
  for (const height of [440, 380, 320, 300]) {
    view.content += 40; // the answer goes on between two steps
    view.height = height;
    resized();
    list.dispatchEvent(new Event("scroll")); // what the browser says about the scroll just made
  }
  expect(list.scrollTop + view.height).toBe(1000);
});

it("lets go of someone who scrolls up while an answer grows", () => {
  const { list, end, view } = conversation(500, 500);
  stayAtEnd(list, end);
  view.content = 1200;
  view.height = 400;
  resized();
  list.scrollTop = 100;
  list.dispatchEvent(new Event("scroll"));
  view.height = 300;
  resized();
  expect(list.scrollTop).toBe(100);
});

it("shows the newest message again when a turned phone wraps the lines anew", () => {
  const { list, end, view } = conversation(300, 700);
  stayAtEnd(list, end);
  Object.assign(view, { width: 200, height: 600, content: 1800 });
  list.dispatchEvent(new Event("scroll")); // the browser's own, before the observer sees the new width
  resized();
  expect(list.scrollTop).toBe(1200);
});
