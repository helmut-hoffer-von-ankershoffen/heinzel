import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { followPanel } from "./panelFollow";

let resized: () => void;
const disconnected = vi.fn();
class Observer {
  constructor(callback: () => void) {
    resized = callback;
  }
  observe() {}
  disconnect = disconnected;
}

beforeEach(() => vi.stubGlobal("ResizeObserver", Observer));
afterEach(() => {
  document.body.replaceChildren();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

function layout() {
  const scroller = document.createElement("div");
  const page = document.createElement("div");
  const panel = document.createElement("section");
  let height = 5000;
  Object.defineProperty(page, "offsetHeight", { get: () => height });
  Object.defineProperty(panel, "offsetTop", { get: () => height });
  const scrollTo = vi.fn();
  scroller.scrollTo = scrollTo as typeof scroller.scrollTo;
  scroller.append(page, panel);
  document.body.append(scroller);
  const stop = followPanel(scroller, page, panel, "smooth");
  return { scroller, page, panel, scrollTo, stop, grow: (change: number) => (height += change) };
}

it("moves the scroll to the panel's new top when the page above it finishes loading", () => {
  const view = layout();
  // The Doctor page's process activity arrives after the header action already scrolled to the panel.
  view.grow(950);
  resized();
  expect(view.scrollTo).toHaveBeenLastCalledWith({ top: 5950, behavior: "smooth" });
  view.grow(-50);
  resized();
  expect(view.scrollTo).toHaveBeenLastCalledWith({ top: 5900, behavior: "smooth" });
  view.stop();
  expect(disconnected).toHaveBeenCalled();
});

it("leaves the scroll alone when the page did not change height", () => {
  const view = layout();
  resized();
  expect(view.scrollTo).not.toHaveBeenCalled();
  view.stop();
});

it.each(["wheel", "touchstart", "pointerdown", "keydown"])("stops following once the person scrolls (%s)", (name) => {
  const view = layout();
  document.body.dispatchEvent(new Event(name, { bubbles: true }));
  view.grow(950);
  resized();
  expect(view.scrollTo).not.toHaveBeenCalled();
  expect(disconnected).toHaveBeenCalled();
});

it.each([
  ["page", "summary"],
  ["page", "input"],
  ["panel", "button"],
] as const)("stops an in-flight native reveal when a %s %s is pressed", (container, tag) => {
  const view = layout();
  const control = document.createElement(tag);
  view[container].append(control);
  view.grow(950);
  resized();
  view.scroller.scrollTop = 3493;
  view.scroller.scrollLeft = 7;
  control.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, isPrimary: true }));
  expect(view.scrollTo.mock.calls).toEqual([
    [{ top: 5950, behavior: "smooth" }],
    [{ top: 3493, left: 7, behavior: "instant" }],
  ]);
  view.grow(50);
  resized();
  expect(view.scrollTo).toHaveBeenCalledTimes(2);
});

it("does nothing once the panel left the scroller", () => {
  const view = layout();
  view.panel.remove();
  view.grow(950);
  resized();
  expect(view.scrollTo).not.toHaveBeenCalled();
  view.stop();
});
