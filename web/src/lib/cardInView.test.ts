import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cardInView } from "./cardInView";

let resized = () => {};
beforeEach(() => {
  vi.useFakeTimers();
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
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** A chat 400 high whose messages end at 1000 and whose card, `size.card` high, stands below them. */
function chat(scrollTop: number) {
  const panel = document.createElement("div");
  const [list, end, card, composer] = [1, 2, 3, 4].map(() => document.createElement("div")) as HTMLElement[];
  if (!list || !end || !card || !composer) throw new Error("no elements");
  list.append(end, card);
  panel.append(list, composer);
  const size = { list: 400, card: 0 };
  list.scrollTop = scrollTop;
  Object.defineProperty(list, "clientHeight", { get: () => size.list });
  list.getBoundingClientRect = () => new DOMRect(0, 0, 300, size.list);
  end.getBoundingClientRect = () => new DOMRect(0, 1000 - list.scrollTop, 300, 0);
  card.getBoundingClientRect = () => new DOMRect(0, 1000 - list.scrollTop, 300, size.card);
  return { list, composer, size, view: cardInView(list, end, card) };
}
/** The card and the room under it end at the lower edge. */
const shown = (card: number) => 1000 + card + 12 - 400;

it("brings a new card into view as far as its buttons, and keeps them there while its last lines load", () => {
  const { list, size, view } = chat(600);
  size.card = 500;
  view.arrived();
  expect(list.scrollTop).toBe(shown(500));
  size.card = 540;
  resized();
  expect(list.scrollTop).toBe(shown(540));
});

it("leaves someone alone who reads further up, until the chat itself is at its end again", () => {
  const { list, size, view } = chat(200);
  size.card = 500;
  view.arrived();
  expect(list.scrollTop).toBe(200);
  list.scrollTop = 600;
  view.offer();
  expect(list.scrollTop).toBe(shown(500));
});

it("waits while the person types or scrolls, and comes when they pause", () => {
  for (const event of ["input", "touchmove", "wheel"]) {
    const { list, composer, size, view } = chat(600);
    const from = event === "input" ? composer : list;
    from.dispatchEvent(new Event(event, { bubbles: true }));
    size.card = 500;
    view.arrived();
    vi.advanceTimersByTime(1500);
    expect(list.scrollTop, event).toBe(600);
    vi.advanceTimersByTime(600);
    expect(list.scrollTop, event).toBe(shown(500));
    view.stop();
  }
});

it("doesn't follow what the person opened in the card", () => {
  const { list, size, view } = chat(600);
  size.card = 500;
  view.arrived();
  list.dispatchEvent(new Event("pointerdown"));
  size.card = 700; // "The whole task" is open now
  resized();
  expect(list.scrollTop).toBe(shown(500));
});

it("shows it when the hidden chat is opened", () => {
  const { list, size, view } = chat(600);
  size.list = 0;
  size.card = 500;
  view.arrived();
  expect(list.scrollTop).toBe(600);
  size.list = 400;
  resized();
  expect(list.scrollTop).toBe(shown(500));
});
