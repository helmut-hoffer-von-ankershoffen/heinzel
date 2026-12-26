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
  Object.defineProperty(list, "scrollHeight", { get: () => view.content });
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

/** What the person does with a finger or a wheel, and the browser's word of it. */
function scroll(list: HTMLElement, to: number) {
  list.scrollTop = to;
  list.dispatchEvent(new Event("scroll"));
}

it("follows an answer while it is written, for whoever is at the end", () => {
  const { list, end, view } = conversation(500, 500);
  const at = stayAtEnd(list, end);
  for (const content of [1040, 1080, 1300]) {
    view.content = content;
    at.grown();
    list.dispatchEvent(new Event("scroll")); // what the browser says about the scroll just made
    expect(list.scrollTop).toBe(content - 500);
  }
  expect(at.follows()).toBe(true);
});

it("lets go at the first line somebody scrolls up, and follows again from the end", () => {
  const { list, end, view } = conversation(500, 500);
  const at = stayAtEnd(list, end);
  scroll(list, 494);
  expect(at.follows()).toBe(false);
  view.content = 1200;
  at.grown();
  expect(list.scrollTop).toBe(494);
  scroll(list, 700);
  view.content = 1300;
  at.grown();
  expect(list.scrollTop).toBe(800);
});

it("lets go of somebody whose scroll the browser has not reported yet", () => {
  const { list, end, view } = conversation(500, 500);
  const at = stayAtEnd(list, end);
  list.scrollTop = 300;
  view.content = 1100;
  at.grown(); // the next words come before the event of that scroll
  expect(list.scrollTop).toBe(300);
  list.dispatchEvent(new Event("scroll"));
  expect(at.follows()).toBe(false);
});

it("goes on following when the next words come before anybody heard that the refused ones left", () => {
  const { list, end, view } = conversation(500, 500);
  const at = stayAtEnd(list, end);
  view.content = 1400;
  at.grown();
  view.content = 1000;
  list.scrollTop = 500; // the browser moves the list back to what is left
  view.content = 1100;
  at.grown();
  expect(list.scrollTop).toBe(600);
});

it("goes on following when an answer that was refused leaves the list", () => {
  const { list, end, view } = conversation(500, 500);
  const at = stayAtEnd(list, end);
  view.content = 1400;
  at.grown();
  view.content = 1000; // the browser moves the list back to what is left
  list.dispatchEvent(new Event("scroll"));
  view.content = 1100;
  at.grown();
  expect(list.scrollTop).toBe(600);
});
