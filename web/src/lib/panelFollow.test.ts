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

/** The room for the panel and the height of its content, below a page of 5000 px; the panel itself is capped. */
function measured(view: ReturnType<typeof layout>, room: number, panelHeight: number) {
  Object.defineProperty(view.scroller, "clientHeight", { value: room });
  Object.defineProperty(view.scroller, "scrollHeight", { get: () => view.panel.offsetTop + panelHeight });
  Object.defineProperty(view.panel, "offsetHeight", { value: Math.min(panelHeight, room) });
}

it("finishes a scroll that was cut short, also while the person types, and then leaves it alone", () => {
  vi.useFakeTimers();
  try {
    const view = layout();
    measured(view, 571, 534);
    const composer = view.panel.appendChild(document.createElement("textarea"));
    view.scroller.scrollTop = 4930; // the browser stopped here: the composer shows, its panel's end does not
    view.scroller.dispatchEvent(new Event("scroll"));
    composer.dispatchEvent(new KeyboardEvent("keydown", { key: "a", bubbles: true }));
    vi.advanceTimersByTime(150);
    expect(view.scrollTo.mock.calls).toEqual([[{ top: 5000, behavior: "smooth" }]]);
    view.scroller.scrollTop = 4963; // as far as it goes
    view.scroller.dispatchEvent(new Event("scroll"));
    vi.advanceTimersByTime(150);
    view.scroller.scrollTop = 4000; // whatever scrolls it later is meant
    view.scroller.dispatchEvent(new Event("scroll"));
    vi.advanceTimersByTime(1000);
    expect(view.scrollTo).toHaveBeenCalledTimes(1);
    view.stop();
  } finally {
    vi.useRealTimers();
  }
});

it.each([
  ["a panel taller than the room", 900, null],
  ["content taller than the room a keyboard leaves", 195, null, 144],
  ["Tab, which moves the focus", 534, "Tab"],
  ["Page Up, which scrolls", 534, "PageUp"],
] as [string, number, string | null, number?][])(
  "does not pull the scroll back for %s",
  (_case, height, key, room = 571) => {
    vi.useFakeTimers();
    try {
      const view = layout();
      measured(view, room, height);
      const field = view.panel.appendChild(document.createElement("textarea"));
      view.scroller.scrollTop = 4700;
      if (key) field.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
      vi.advanceTimersByTime(1000);
      expect(view.scrollTo).not.toHaveBeenCalled();
      view.stop();
    } finally {
      vi.useRealTimers();
    }
  },
);

it("keeps the field in use when the page grows above a panel that runs over, but follows one without focus", () => {
  const view = layout();
  measured(view, 144, 195);
  const field = view.panel.appendChild(document.createElement("textarea"));
  field.focus();
  view.grow(50);
  resized();
  expect(view.scrollTo).not.toHaveBeenCalled();
  field.blur();
  view.grow(50);
  resized();
  expect(view.scrollTo).toHaveBeenLastCalledWith({ top: 5100, behavior: "smooth" });
  view.stop();
});

it("gives up when something keeps cutting the scroll short", () => {
  vi.useFakeTimers();
  try {
    const view = layout();
    measured(view, 571, 534);
    vi.advanceTimersByTime(5000);
    expect(view.scrollTo).toHaveBeenCalledTimes(3);
    view.stop();
  } finally {
    vi.useRealTimers();
  }
});
