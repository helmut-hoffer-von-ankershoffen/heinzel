import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { type Below, cardInView } from "./cardInView";

let resized = () => {};
const watched = new Set<Element>();
beforeEach(() => {
  watched.clear();
  vi.useFakeTimers();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe(element: Element) {
        watched.add(element);
      }
      unobserve(element: Element) {
        watched.delete(element);
      }
      disconnect() {}
    },
  );
});
afterEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/**
 * A chat 400 high whose messages end at 1000 and whose cards stand below them, `size.cards` high, 12 apart.
 */
function chat(scrollTop: number, follows?: () => boolean, told?: (below: Below) => void, reads?: () => boolean) {
  const panel = document.createElement("div");
  const [list, end, card, composer] = [1, 2, 3, 4].map(() => document.createElement("div")) as HTMLElement[];
  if (!list || !end || !card || !composer) throw new Error("no elements");
  list.append(end, card);
  panel.append(list, composer);
  document.body.append(panel);
  const size = { list: 400, wide: 300, end: 1000, cards: [] as number[] };
  let top = scrollTop;
  // As in a browser: never above the beginning, never below the end.
  const longest = () => size.end + size.cards.reduce((sum, each) => sum + each + 12, 0) - size.list;
  Object.defineProperty(list, "scrollTop", {
    get: () => top,
    set: (to: number) => {
      top = Math.trunc(Math.max(0, Math.min(to, longest()))); // WebKit knows whole numbers only
    },
  });
  Object.defineProperty(list, "clientHeight", { get: () => size.list });
  Object.defineProperty(list, "clientWidth", { get: () => size.wide });
  list.getBoundingClientRect = () => new DOMRect(0, 0, 300, size.list);
  end.getBoundingClientRect = () => new DOMRect(0, size.end - list.scrollTop, 300, 0);
  /** hz draws one more card, in front of the others or behind them. */
  const draw = (height: number, where: "append" | "prepend" = "append") => {
    const one = document.createElement("section");
    one.setAttribute("data-asks-you", "");
    size.cards[where === "append" ? "push" : "unshift"](height);
    card[where](one);
    const place = () => [...card.children].indexOf(one);
    Object.defineProperty(one, "clientHeight", { get: () => size.cards[place()] });
    one.getBoundingClientRect = () => {
      const above = size.cards.slice(0, place()).reduce((sum, each) => sum + each + 12, 0);
      return new DOMRect(0, size.end + above - list.scrollTop, 300, size.cards[place()]);
    };
    return one;
  };
  const answer = (one: Element) => {
    size.cards.splice([...card.children].indexOf(one), 1);
    one.remove();
  };
  return { list, composer, size, draw, answer, view: cardInView(list, end, card, follows, told, reads) };
}
/** The card and the room under it end at the lower edge. */
const shown = (card: number) => 1000 + card + 12 - 400;
/** What an observer of the page hears comes after the change. */
const told = () => vi.advanceTimersByTimeAsync(0);

it("drops a removed message from the resize targets while keeping the card list", async () => {
  const { list, view } = chat(600);
  const row = document.createElement("div");
  list.prepend(row);
  await told();
  expect(watched.has(row)).toBe(true);
  row.remove();
  await told();
  expect(watched.has(row)).toBe(false);
  expect(watched.has(list)).toBe(true);
  view.stop();
});

it("brings a new card into view as far as its buttons, and keeps them there while its last lines load", () => {
  const { list, size, draw, view } = chat(600);
  draw(300);
  view.arrived();
  expect(list.scrollTop).toBe(shown(300));
  size.cards = [340];
  resized();
  expect(list.scrollTop).toBe(shown(340));
});

it("shows the beginning of a card taller than the list, also after a look at the page behind", () => {
  const { list, size, draw, view } = chat(600, () => true);
  draw(700);
  view.arrived();
  expect(list.scrollTop).toBe(1000 - 12);
  size.list = 0;
  resized();
  size.list = 400;
  list.scrollTop = 612; // the end of the messages, which is what a chat shows that comes to the front
  resized();
  expect(list.scrollTop).toBe(1000 - 12);
});

it("lets the top of a card go for its buttons where only a little is missing", () => {
  const { size, draw, view } = chat(600, () => true);
  const card = draw(404);
  view.arrived();
  expect(card.getBoundingClientRect().bottom).toBe(400);
  size.cards = [430.4]; // its last line loads
  resized();
  const { bottom } = card.getBoundingClientRect();
  expect(bottom).toBeLessThanOrEqual(400);
  expect(bottom).toBeGreaterThan(399);
  size.cards = [500]; // and then it is too tall for that: its beginning
  resized();
  expect(card.getBoundingClientRect().top).toBe(12);
  size.cards = [430];
  resized();
  expect(card.getBoundingClientRect().bottom).toBe(400);
  size.list = 460; // the field below is lower again: all of it
  resized();
  expect(card.getBoundingClientRect().top).toBeGreaterThanOrEqual(12);
  expect(card.getBoundingClientRect().bottom).toBeLessThanOrEqual(460);
});

/** Buttons 32 high that end `under` above the card's end, and what is folded there with a button of its own. */
function buttons(card: Element, under: number) {
  const [yes, details, copy] = [1, 2, 3].map((n) => document.createElement(n === 2 ? "details" : "button"));
  if (!yes || !details || !copy) throw new Error("no elements");
  details.append(copy);
  card.append(yes, details);
  const from = (up: number) => () => new DOMRect(0, card.getBoundingClientRect().bottom - up - 32, 100, 32);
  yes.getBoundingClientRect = from(under);
  copy.getBoundingClientRect = from(0);
  return yes;
}

it.each([
  ["in view already: its beginning stays", 430, 12],
  ["in view to the pixel: its beginning stays", 436, 12],
  ["slightly out: they come in", 460, -12],
  ["far out: its beginning", 520, 12],
])("measures a card to its buttons, not to what is folded under them, %s", (_, height, top) => {
  const { list, draw, view } = chat(600, () => true);
  const card = draw(height);
  const yes = buttons(card, 60);
  view.arrived();
  expect(card.getBoundingClientRect().top).toBe(top);
  if (height < 500) expect(yes.getBoundingClientRect().bottom).toBeLessThanOrEqual(400 - 12);
  const stands = list.scrollTop;
  view.offer();
  resized();
  expect(list.scrollTop).toBe(stands);
});

it("brings the buttons back when a lower list hides them, and moves nothing while only the details go", () => {
  const { list, size, draw, view } = chat(600, () => true);
  const card = draw(300);
  const yes = buttons(card, 60);
  view.arrived();
  const stands = list.scrollTop;
  list.dispatchEvent(new Event("pointerdown"));
  size.list = 360; // the field below grows by a line or two
  resized();
  expect(list.scrollTop).toBe(stands);
  size.list = 280;
  resized();
  expect(yes.getBoundingClientRect().bottom).toBeLessThanOrEqual(280);
  expect(card.getBoundingClientRect().top).toBeGreaterThanOrEqual(0);
});

it.each([false, true])(
  "shows a late card's buttons after a long draft clears unless someone scrolled (%s)",
  (scrolled) => {
    const { list, size, composer, draw, view } = chat(860, () => true);
    const field = document.createElement("textarea");
    composer.append(field);
    size.list = 141;
    resized();
    const card = draw(282);
    const yes = buttons(card, 62);
    view.arrived();
    expect(card.getBoundingClientRect().top).toBe(12);
    expect(yes.getBoundingClientRect().bottom).toBeGreaterThan(size.list);
    if (scrolled) {
      list.dispatchEvent(new Event("wheel"));
      list.scrollTop -= 60;
      list.dispatchEvent(new Event("scroll"));
    }
    field.dispatchEvent(new Event("input", { bubbles: true }));
    size.list = 234;
    if (!scrolled) list.scrollTop -= 93; // The newest line stayed at the same distance from the bottom.
    const before = list.scrollTop;
    resized();
    if (scrolled) expect(list.scrollTop).toBe(before);
    else expect(yes.getBoundingClientRect().bottom).toBeLessThanOrEqual(size.list);
  },
);

it("leaves a card whose top went where the person has put it", () => {
  const { list, size, draw, view } = chat(600, () => true);
  draw(430);
  view.arrived();
  list.dispatchEvent(new Event("pointerdown"));
  list.scrollTop = 1010; // they look at its top
  list.dispatchEvent(new Event("scroll"));
  size.cards = [500]; // and open something in it
  resized();
  expect(list.scrollTop).toBe(1010);
});

it.each(["append", "prepend"] as const)(
  "never moves the card before the person for another one (%s)",
  async (where) => {
    const below = vi.fn();
    const { list, draw, answer, view } = chat(600, undefined, below);
    const first = draw(200);
    view.arrived();
    const stands = first.getBoundingClientRect().top;
    const second = draw(300, where);
    view.arrived();
    await told();
    resized();
    expect(first.getBoundingClientRect().top).toBe(stands);
    if (where === "append") {
      expect(below).toHaveBeenLastCalledWith({ count: 1, more: true });
      list.dispatchEvent(new Event("pointerdown"));
      answer(first);
      await told();
      expect(second.getBoundingClientRect().bottom).toBe(400 - 12);
      expect(below).toHaveBeenLastCalledWith({ count: 0, more: true });
    }
  },
);

it("keeps the card where it stands when an answer grows above it, and when another one comes then", async () => {
  const { list, size, draw, view } = chat(600);
  const first = draw(100);
  view.arrived();
  const stands = first.getBoundingClientRect().top;
  size.end += 80;
  list.prepend(document.createElement("p"));
  await told();
  expect(first.getBoundingClientRect().top).toBe(stands);
  draw(300);
  view.arrived();
  await told();
  expect(first.getBoundingClientRect().top).toBe(stands);
});

it("has the last word when a late row sent the list to the end of its messages", () => {
  const { list, size, draw, view } = chat(600);
  const first = draw(300);
  view.arrived();
  const stands = first.getBoundingClientRect().top;
  size.end += 320;
  list.scrollTop = size.end + 12 - 400;
  resized();
  expect(first.getBoundingClientRect().top).toBe(stands);
});

it.each([
  [200, 1000 + 200 + 12 - 400],
  [700, 1000], // its beginning
])("shows a card of %i that was there before the messages of a chat that opens", async (height, stands) => {
  const { list, size, draw, view } = chat(0, () => true);
  size.end = 0;
  draw(height);
  view.arrived();
  size.end = 1000; // the messages are read, and the chat goes to its newest one
  list.scrollTop = 612;
  await told();
  list.dispatchEvent(new Event("scroll"));
  view.offer();
  expect(list.scrollTop).toBe(stands);
  size.end += 220; // and one of them loads late
  list.scrollTop = size.end + 12 - 400;
  resized();
  expect(list.scrollTop).toBe(stands + 220);
});

it("leaves someone alone who reads further up, until the chat itself is at its end again", () => {
  const { list, draw, view } = chat(200);
  draw(300);
  view.arrived();
  expect(list.scrollTop).toBe(200);
  list.scrollTop = 600;
  view.offer();
  expect(list.scrollTop).toBe(shown(300));
});

it("comes when the last lines of an answer moved the end down and nobody scrolled up", () => {
  for (const [stayed, top] of [
    [true, shown(300)],
    [false, 560],
  ] as const) {
    const { list, draw, view } = chat(560, () => stayed); // the end lies 40 below the edge
    draw(300);
    view.arrived();
    expect(list.scrollTop).toBe(top);
  }
});

it("waits while the person types or scrolls, and comes when they pause", () => {
  for (const event of ["input", "touchmove", "wheel"]) {
    const { list, composer, draw, view } = chat(600);
    const from = event === "input" ? composer : list;
    from.dispatchEvent(new Event(event, { bubbles: true }));
    draw(300);
    view.arrived();
    vi.advanceTimersByTime(1500);
    expect(list.scrollTop, event).toBe(600);
    vi.advanceTimersByTime(600);
    expect(list.scrollTop, event).toBe(shown(300));
    view.stop();
  }
});

it("doesn't follow what the person opened in the card", () => {
  const { list, size, draw, view } = chat(600);
  draw(300);
  view.arrived();
  list.dispatchEvent(new Event("pointerdown"));
  size.cards = [380]; // something in it was opened
  resized();
  expect(list.scrollTop).toBe(shown(300));
});

it("shows it when the hidden chat is opened", () => {
  const { list, size, draw, view } = chat(600);
  size.list = 0;
  draw(300);
  view.arrived();
  expect(list.scrollTop).toBe(600);
  size.list = 400;
  resized();
  expect(list.scrollTop).toBe(shown(300));
});

it("holds the card to the pixel while an answer grows above it, line by line", () => {
  const { list, size, draw, view } = chat(600, () => true);
  const card = draw(300);
  view.arrived();
  const stands = card.getBoundingClientRect().top;
  list.dispatchEvent(new Event("pointerdown"));
  for (let line = 0; line < 60; line++) {
    size.end += 22.4;
    resized();
    list.dispatchEvent(new Event("scroll"));
    expect(Math.abs(card.getBoundingClientRect().top - stands)).toBeLessThan(2);
  }
});

it("counts only what waits for an answer", () => {
  const said = vi.fn();
  const { draw, view } = chat(600, () => true, said);
  draw(300);
  view.arrived();
  const letter = draw(200);
  letter.removeAttribute("data-asks-you");
  letter.setAttribute("data-card", "");
  resized();
  expect(said).not.toHaveBeenCalledWith(expect.objectContaining({ count: 1 }));
});

it.each([
  ["at once", false],
  ["width first, as WebKit tells it", true],
])("keeps the card before the person when the phone is turned: %s", (_, twice) => {
  const { list, size, draw, view } = chat(600, () => true);
  const card = draw(200);
  view.arrived();
  Object.assign(size, { wide: 700, end: 640 });
  if (twice) resized();
  // The page beside it comes back, and WebKit tells of the scroll before the new width.
  Object.assign(size, { wide: 600, end: 1400 });
  list.dispatchEvent(new Event("scroll"));
  size.list = 260;
  list.scrollTop = 1400 + 12 - 260; // the chat went to its newest message
  resized();
  expect(card.getBoundingClientRect().bottom).toBe(260 - 12);
});

it("leaves what the person opened where it is, says that a card waits below, and shows it once they are done", () => {
  let reads = true;
  let said: Below | undefined;
  const { list, size, draw, view } = chat(
    600,
    () => false,
    (below) => {
      said = below;
    },
    () => reads,
  );
  draw(200);
  view.arrived();
  resized();
  expect(list.scrollTop).toBe(600);
  expect(said).toEqual({ count: 1, more: false });
  reads = false;
  view.offer();
  expect(list.scrollTop).toBe(shown(200));
  // The card is before them, and they open a step above it: the step stays, not the card.
  reads = true;
  size.end += 150;
  resized();
  expect(list.scrollTop).toBe(shown(200));
});

it("brings the card of an answer at once when the message is sent, though it was typed a moment ago", () => {
  const { list, composer, draw, view } = chat(600);
  const field = document.createElement("textarea");
  composer.append(field);
  field.value = "wear a hat";
  field.dispatchEvent(new Event("input", { bubbles: true }));
  draw(300);
  view.arrived();
  expect(list.scrollTop).toBe(600); // still typing
  field.value = ""; // sent
  view.offer();
  expect(list.scrollTop).toBe(shown(300));
});

it("keeps the buttons in view when a line comes into the card itself, also after a look around", async () => {
  const { list, size, draw, view } = chat(600);
  draw(300);
  view.arrived();
  list.dispatchEvent(new Event("pointerdown"));
  await vi.advanceTimersByTimeAsync(1_500);
  size.cards = [330]; // “This question has changed”
  resized();
  expect(list.scrollTop).toBe(shown(330));
});
