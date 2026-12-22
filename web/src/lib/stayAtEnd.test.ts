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

/** A 1000 px conversation in a list of the given height; the browser clamps its scroll position. */
function conversation(height: number, scrollTop: number) {
  const list = document.createElement("div");
  const end = document.createElement("div");
  let top = scrollTop;
  const view = { height };
  Object.defineProperty(list, "clientHeight", { get: () => view.height });
  Object.defineProperty(list, "scrollTop", {
    get: () => Math.min(top, 1000 - view.height),
    set: (value: number) => {
      top = Math.max(0, Math.min(value, 1000 - view.height));
    },
  });
  list.getBoundingClientRect = () => new DOMRect(0, 0, 300, view.height);
  end.getBoundingClientRect = () => new DOMRect(0, 988 - list.scrollTop, 300, 0);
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
