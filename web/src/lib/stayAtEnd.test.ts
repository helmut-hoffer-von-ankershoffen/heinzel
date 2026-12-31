import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { broughtIntoView, showEnd, stayAtEnd, staysHere } from "./stayAtEnd";

let resized = () => {};
/** The rows of the list the observer watches, beside the list itself. */
let watched: Element[] = [];
beforeEach(() => {
  watched = [];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe(element: Element) {
        watched.push(element);
      }
      unobserve(element: Element) {
        watched = watched.filter((row) => row !== element);
      }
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

it("keeps the newest line visible when WebKit rounds the two keyboard heights in opposite directions", () => {
  const { list, end, view } = conversation(52, 2223, 2288);
  let exact = 52.40625;
  list.getBoundingClientRect = () => new DOMRect(0, 0, 300, exact);
  stayAtEnd(list, end);
  for (exact of [63.609375, 52.40625]) {
    view.height = Math.round(exact);
    resized();
    expect(end.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom).toBeLessThanOrEqual(1);
    list.dispatchEvent(new Event("scroll"));
  }
  expect(list.scrollTop).toBe(2223);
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

it("leaves someone a little above the end there, though a taller list shows the end for a moment", () => {
  const { list, end, view } = conversation(260, 740);
  stayAtEnd(list, end);
  list.scrollTop = 680;
  list.dispatchEvent(new Event("scroll"));
  // A phone in landscape: the bar above goes as the person writes, then the keyboard comes, and both go back.
  for (const height of [310, 60, 260]) {
    view.height = height;
    resized();
  }
  expect(list.scrollTop).toBe(680);
});

it.each([
  [733, false],
  [726, true],
])("keeps the reading position through a browser clamp to %i (scroll event first: %s)", (clamped, first) => {
  const { list, end, view } = conversation(174, 826);
  const at = stayAtEnd(list, end);
  scroll(list, 766); // 60 px above the bottom
  view.height = 267; // The bars disappear before the keyboard shrinks the viewport.
  list.scrollTop = clamped;
  if (first) list.dispatchEvent(new Event("scroll"));
  resized();
  if (!first) list.dispatchEvent(new Event("scroll"));
  expect(at.follows()).toBe(false);
  for (const height of [59, 24, 167, 174]) {
    view.height = height;
    resized();
    expect(list.scrollTop).toBe(766);
  }
});

it.each([true, false])(
  "restores the reader after WebKit clips again while the bars return (scroll first: %s)",
  (first) => {
    const { list, end, view } = conversation(113, 2299, 2412);
    const at = stayAtEnd(list, end);
    scroll(list, 2239); // 60 px above the bottom.
    view.height = 267;
    scroll(list, 2138);
    resized();
    for (const height of [59, 24]) {
      view.height = height;
      resized();
      list.dispatchEvent(new Event("scroll"));
      expect(list.scrollTop).toBe(2239);
    }
    // With the keyboard gone, WebKit briefly fits 194 px before the header and tabs are laid out.
    view.height = 106;
    list.scrollTop = 2218;
    if (first) list.dispatchEvent(new Event("scroll"));
    resized();
    if (!first) list.dispatchEvent(new Event("scroll"));
    view.height = 113;
    resized();
    expect(list.scrollTop).toBe(2239);
    expect(at.follows()).toBe(false);
  },
);

it("keeps the original reading position when a reply grows underneath during the clamp", () => {
  const { list, end, view } = conversation(174, 826);
  const at = stayAtEnd(list, end);
  scroll(list, 766);
  view.height = 267;
  list.scrollTop = 733;
  resized();
  view.content += 20;
  at.grown();
  resized(); // The reply grows while the list still has the same height.
  view.height = 59;
  resized();
  expect(list.scrollTop).toBe(766);
  expect(at.follows()).toBe(false);
});

it.each([true, false])("keeps a touch scroll during the clamp (scroll event before the resize: %s)", (first) => {
  const { list, end, view } = conversation(174, 826);
  const at = stayAtEnd(list, end);
  scroll(list, 766);
  view.height = 267;
  list.scrollTop = 733;
  list.dispatchEvent(new Event("touchmove"));
  list.scrollTop = 723;
  if (first) list.dispatchEvent(new Event("scroll"));
  resized();
  if (!first) list.dispatchEvent(new Event("scroll"));
  view.height = 59;
  resized();
  expect(list.scrollTop).toBe(723);
  expect(at.follows()).toBe(false);
});

it("keeps the position reached by scrolling while the reading position is clamped", () => {
  const { list, end, view } = conversation(174, 826);
  const at = stayAtEnd(list, end);
  scroll(list, 766);
  view.height = 267;
  list.scrollTop = 733;
  resized();
  list.dispatchEvent(new Event("touchmove"));
  scroll(list, 670);
  for (const height of [59, 174]) {
    view.height = height;
    resized();
    expect(list.scrollTop).toBe(670);
  }
  expect(at.follows()).toBe(false);
});

it("takes back nothing of a finger's way up once the taller list was seen at its end", () => {
  const { list, end, view } = conversation(300, 600);
  stayAtEnd(list, end);
  view.height = 600; // the keyboard goes: the browser moves the list to its end and says so
  list.dispatchEvent(new Event("scroll"));
  list.scrollTop = 397; // the finger goes on before the observer looks
  resized();
  expect(list.scrollTop).toBe(397);
});

it("comes back to the very end when the browser moves a taller list up further than it grew", () => {
  const { list, end, view } = conversation(222, 778);
  stayAtEnd(list, end);
  // WebKit laid the page out twice for one change: with 274 px for the list first, and then with these 267.
  view.height = 267;
  list.scrollTop = 1000 - 274;
  list.dispatchEvent(new Event("scroll"));
  for (const height of [59, 24, 171, 178, 222]) {
    view.height = height;
    resized();
  }
  expect(list.scrollTop).toBe(778);
});

it("keeps the newest line flush with the edge after scrolling away the bottom padding", () => {
  const { list, end, view } = conversation(24, 2270, 2294);
  stayAtEnd(list, end);
  list.scrollTop = 2258;
  list.dispatchEvent(new Event("scroll"));
  // The keyboard hides the bars. WebKit scrolls for an intermediate height before settling at 92.
  view.height = 92;
  list.scrollTop = 2185;
  list.dispatchEvent(new Event("scroll"));
  resized();
  expect(list.scrollTop).toBe(2190);
  view.height = 24;
  resized();
  expect(list.scrollTop).toBe(2258);
});

it.each(["wheel", "touchmove"])("takes back nothing of a %s that moves the list just as it gets taller", (type) => {
  const { list, end, view } = conversation(222, 778);
  stayAtEnd(list, end);
  list.dispatchEvent(new Event(type));
  view.height = 267;
  list.scrollTop = 1000 - 274;
  list.dispatchEvent(new Event("scroll"));
  resized();
  expect(list.scrollTop).toBe(726);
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

it.each([
  ["at once, and tells of it last", ["wide", "observer", "scroll"]],
  ["at once, and tells of it first", ["wide", "scroll", "observer"]],
  ["in two steps, and tells of it between them", ["observer", "wide", "scroll", "observer"]],
])("knows a turned phone's taller list stands at its end: it grows %s", (_, steps) => {
  const { list, end, view } = conversation(200, 1817, 2017);
  const at = stayAtEnd(list, end);
  list.scrollTop = 1757; // in landscape, a little above the end
  list.dispatchEvent(new Event("scroll"));
  view.height = 596;
  list.scrollTop = 1421; // the browser's own doing: there is no more below
  const step = {
    wide: () => {
      view.width = 200;
    },
    scroll: () => list.dispatchEvent(new Event("scroll")),
    observer: () => resized(),
  };
  for (const name of steps) step[name as keyof typeof step]();
  expect(at.follows()).toBe(true);
  // The keyboard opens, the phone is turned back, and the keyboard goes.
  for (const [width, height] of [
    [200, 234],
    [300, 60],
    [300, 200],
  ] as const) {
    Object.assign(view, { width, height });
    resized();
  }
  expect(list.scrollTop).toBe(1817);
});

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

/** The conversation with rows in it, as the chat has them: the end is one of them, and a card stands below it. */
function withRows() {
  const made = conversation(500, 500);
  const [row, card] = [document.createElement("div"), document.createElement("div")];
  made.list.append(row, made.end, card);
  return { ...made, row, card };
}

it("goes along when a line or a button under the newest message loads after it", () => {
  const { list, end, view, row, card } = withRows();
  const at = stayAtEnd(list, end);
  at.shown();
  expect(watched).toContain(row);
  expect(watched).not.toContain(card);
  view.content = 1080;
  resized();
  expect(list.scrollTop).toBe(580);
});

it("goes along when the browser has moved the list by a part of what grew, before or after it says so", () => {
  for (const says of [true, false]) {
    const { list, end, view } = withRows();
    const at = stayAtEnd(list, end);
    at.shown();
    view.content = 1700;
    list.scrollTop = 960; // Chromium keeps the lines it shows where they are
    if (says) list.dispatchEvent(new Event("scroll"));
    resized();
    expect(list.scrollTop).toBe(1200);
  }
});

it.each([300, 700])("goes along with a late row that comes in one frame with a list now %d high", (height) => {
  const { list, end, view } = withRows();
  const at = stayAtEnd(list, end);
  at.shown();
  view.height = height;
  view.content = 3000;
  resized(); // once for both
  expect(list.scrollTop).toBe(3000 - height);
  view.height = 500;
  resized();
  expect(list.scrollTop).toBe(2500);
});

it.each([true, false])(
  "takes back no scroll down made in one frame with the keyboard going (touched: %s)",
  (touched) => {
    const { list, end, view } = withRows();
    const at = stayAtEnd(list, end);
    at.shown();
    if (touched) list.dispatchEvent(new Event("click"));
    view.height = 700;
    view.content = 3000;
    list.scrollTop = 2300;
    list.dispatchEvent(new Event("scroll"));
    resized();
    expect(list.scrollTop).toBe(2300);
  },
);

it("keeps a card that was brought into view when the keyboard opens and closes", () => {
  const { list, end, view } = withRows();
  const at = stayAtEnd(list, end);
  at.shown();
  end.getBoundingClientRect = () => new DOMRect(0, 988 - list.scrollTop, 300, 0);
  view.content = 1200; // the card below the end
  list.scrollTop = 700;
  list.dispatchEvent(new Event("scroll"));
  view.height = 300;
  resized();
  expect(list.scrollTop).toBe(900);
  view.height = 500;
  resized();
  expect(list.scrollTop).toBe(700);
});

it("follows again somebody who went up and back to the end without a touch while the answer grew", () => {
  const { list, end, view } = withRows();
  const at = stayAtEnd(list, end);
  at.shown();
  list.scrollTop = 300;
  list.dispatchEvent(new Event("scroll"));
  expect(at.follows()).toBe(false);
  view.content = 1100;
  list.scrollTop = 600;
  list.dispatchEvent(new Event("scroll"));
  expect(at.follows()).toBe(true);
});

it("goes along when a row got shorter, and the browser tells of it only once the next one is longer", () => {
  const { list, end, view } = withRows();
  const at = stayAtEnd(list, end);
  at.shown();
  view.content = 830; // the browser moves the list up with its end
  resized();
  view.content = 1050;
  list.scrollTop = 330;
  list.dispatchEvent(new Event("scroll"));
  resized();
  expect(at.follows()).toBe(true);
  expect(list.scrollTop).toBe(550);
});

it("stops listening to a removed row and listens again if it returns", async () => {
  const { list, end, row } = withRows();
  const at = stayAtEnd(list, end);
  expect(watched).toContain(row);
  row.remove();
  await Promise.resolve();
  expect(watched).not.toContain(row);
  list.insertBefore(row, end);
  await Promise.resolve();
  expect(watched).toContain(row);
  at.stop();
});

it("watches a row that comes later, too", async () => {
  const { list, end } = withRows();
  stayAtEnd(list, end);
  const later = document.createElement("div");
  list.insertBefore(later, end);
  await vi.waitFor(() => expect(watched).toContain(later));
});

it.each(["pointerdown", "keydown", "wheel", "touchmove", "click"])(
  "stays when the person opened something there themselves: %s",
  (what) => {
    const { list, end, view } = withRows();
    const at = stayAtEnd(list, end);
    at.shown();
    list.dispatchEvent(new Event(what));
    view.content = 1080;
    resized();
    expect(list.scrollTop).toBe(500);
    list.scrollTop = 580; // the next message is brought into view
    at.shown();
    view.content = 1100;
    resized();
    expect(list.scrollTop).toBe(600);
  },
);

/** A press on something in the list, and what it opens; `to` is where it is brought into view. */
function opens({ list, row }: ReturnType<typeof withRows>, to: number) {
  row.dispatchEvent(new Event("pointerdown", { bubbles: true }));
  row.dispatchEvent(new Event("click", { bubbles: true }));
  staysHere(row, true);
  list.scrollTop = to;
  list.dispatchEvent(new Event("scroll"));
}

it("leaves what somebody opened where it is while the answer goes on, though the end was in view", () => {
  const made = withRows();
  const { list, end, view } = made;
  const at = stayAtEnd(list, end);
  at.shown();
  view.content = 1080;
  opens(made, 580); // the end is in view again
  expect([at.follows(), at.reads()]).toEqual([false, true]);
  for (const content of [1200, 1400]) {
    view.content = content;
    at.grown();
    resized();
    list.dispatchEvent(new Event("scroll"));
  }
  expect(list.scrollTop).toBe(580);
});

it("goes along again once they went back to the end, folded it there, or sent a message", () => {
  const back = [
    ({ list, view }: ReturnType<typeof withRows>) => {
      view.content = 1200; // it went on below them
      list.dispatchEvent(new Event("wheel"));
      scroll(list, view.content - view.height);
    },
    ({ row }: ReturnType<typeof withRows>) => staysHere(row, false),
    ({ list, view }: ReturnType<typeof withRows>, at: ReturnType<typeof stayAtEnd>) => {
      at.release();
      list.scrollTop = view.content - view.height;
      at.shown();
    },
  ];
  for (const goes of back) {
    const made = withRows();
    const at = stayAtEnd(made.list, made.end);
    opens(made, 500);
    goes(made, at);
    expect([at.follows(), at.reads()]).toEqual([true, false]);
    made.view.content = 1300;
    at.grown();
    expect(made.list.scrollTop).toBe(800);
  }
});

it("does not go along when they scroll in what they opened, but not to the end", () => {
  const made = withRows();
  const at = stayAtEnd(made.list, made.end);
  opens(made, 500);
  made.view.content = 1600;
  made.list.dispatchEvent(new Event("wheel"));
  scroll(made.list, 700);
  at.grown();
  expect([made.list.scrollTop, at.reads()]).toEqual([700, true]);
});

/** A line below the end that a press opens to more, and folds again; the page brings what it opens into view. */
function looksAtTheLine({ list, view }: ReturnType<typeof withRows>, how: string) {
  const line = document.createElement("button");
  list.append(line);
  const press = (type: string) => {
    if (type === "keyboard") line.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    else line.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    line.dispatchEvent(new Event("click", { bubbles: true }));
  };
  press(how);
  view.content += 200;
  list.scrollTop = view.content - view.height;
  broughtIntoView(list);
  list.dispatchEvent(new Event("scroll"));
  press(how);
  view.content -= 200;
  list.scrollTop = view.content - view.height; // folded: the browser moves the list back to its end
  list.dispatchEvent(new Event("scroll"));
}

it.each(["a finger", "keyboard"])(
  "leaves what they opened there when the line of now is opened and folded: %s",
  (how) => {
    for (const scrolledBefore of [false, true]) {
      const made = withRows();
      const at = stayAtEnd(made.list, made.end);
      opens(made, 500);
      if (scrolledBefore) {
        made.view.content = 1010;
        made.list.dispatchEvent(new Event("wheel"));
        scroll(made.list, 480);
      }
      looksAtTheLine(made, how);
      const stands = made.list.scrollTop;
      expect([at.follows(), at.reads()]).toEqual([false, true]);
      for (const content of [1300, 1500]) {
        made.view.content = content; // two steps come
        at.grown();
        resized();
        made.list.dispatchEvent(new Event("scroll"));
      }
      expect(made.list.scrollTop).toBe(stands);
    }
  },
);

it("does not take a list that got shorter for their way back to the end", () => {
  const made = withRows();
  const at = stayAtEnd(made.list, made.end);
  opens(made, 500);
  made.view.content = 1400;
  resized();
  made.list.dispatchEvent(new Event("wheel"));
  scroll(made.list, 700);
  made.view.content = 1100; // the browser moves it to 600, which is the end
  made.list.dispatchEvent(new Event("scroll"));
  expect([at.follows(), at.reads()]).toEqual([false, true]);
});

it("takes the scroll bar for a hand that moves the list", () => {
  const made = withRows();
  const at = stayAtEnd(made.list, made.end);
  opens(made, 500);
  made.view.content = 1200;
  made.list.dispatchEvent(new Event("pointerdown"));
  scroll(made.list, 700);
  expect([at.follows(), at.reads()]).toEqual([true, false]);
});

it("still leaves one thing where it is when another one that was opened is folded", () => {
  const made = withRows();
  const at = stayAtEnd(made.list, made.end);
  const step = document.createElement("div");
  made.row.append(step);
  opens(made, 500);
  staysHere(step, true);
  staysHere(step, false);
  expect(at.reads()).toBe(true);
  staysHere(made.row, false);
  expect([at.follows(), at.reads()]).toEqual([true, false]);
});

it("does not go up again from a card that was brought into view, nor down for somebody who reads further up", () => {
  const { list, end, view } = withRows();
  const at = stayAtEnd(list, end);
  at.shown();
  view.content = 1200;
  end.getBoundingClientRect = () => new DOMRect(0, 988 - list.scrollTop, 300, 0);
  list.scrollTop = 700;
  resized();
  expect(list.scrollTop).toBe(700);
  list.scrollTop = 100;
  list.dispatchEvent(new Event("scroll"));
  view.content = 1300;
  resized();
  expect(list.scrollTop).toBe(100);
});

it("shows the end when a phone brings the chat to the front, and again with something new in it", () => {
  const { list, end, view } = conversation(0, 0);
  const atEnd = stayAtEnd(list, end);
  view.height = 500;
  resized();
  expect(list.scrollTop).toBe(500);
  expect(atEnd.follows()).toBe(true);
  view.height = 0;
  resized();
  view.content = 1400;
  view.height = 500;
  resized();
  expect(list.scrollTop).toBe(900);
});

it("stays at a found message when the chat comes to the front", () => {
  const { list, end, view } = conversation(0, 0);
  stayAtEnd(list, end, () => false);
  view.height = 500;
  resized();
  expect(list.scrollTop).toBe(0);
});

it("leaves a card below the end in view, and comes up only for an end out of sight", () => {
  const { list, end, view } = conversation(500, 500);
  const atEnd = stayAtEnd(list, end);
  const card = 300;
  end.getBoundingClientRect = () => new DOMRect(0, view.content - card - 12 - list.scrollTop, 300, 0);
  view.content += card;
  list.scrollTop = 800; // down to the card's buttons
  atEnd.shown();
  atEnd.grown();
  expect(list.scrollTop).toBe(800);
  end.getBoundingClientRect = () => new DOMRect(0, 700 - list.scrollTop, 300, 0);
  showEnd(list, end);
  expect(list.scrollTop).toBe(212);
});

it("stays at a tall card when a row above the end loads late, though the end is out of sight", () => {
  const { list, end, view } = withRows();
  const at = stayAtEnd(list, end);
  at.shown();
  view.content = 1700; // the card is taller than the list
  end.getBoundingClientRect = () => new DOMRect(0, 1088 - list.scrollTop, 300, 0);
  list.scrollTop = 1200;
  resized();
  expect(list.scrollTop).toBe(1200);
});

it("goes along with a late row also where the phone brought the chat to the front", () => {
  const { list, end, view } = withRows();
  view.height = 0;
  const at = stayAtEnd(list, end);
  at.shown(); // the newest message came while nobody saw the list
  view.height = 500;
  resized();
  expect(list.scrollTop).toBe(500);
  view.content = 1080;
  resized();
  expect(list.scrollTop).toBe(580);
});

it("keeps the message being read at the upper edge when the list gets another width", () => {
  const { list, end, view } = conversation(500, 500, 2000);
  // Two long messages: narrower, each of them needs half as much room again.
  let each = 1000;
  const row = (at: number) => {
    const element = list.appendChild(document.createElement("div"));
    element.getBoundingClientRect = () => new DOMRect(0, at * each - list.scrollTop, 300, each);
  };
  row(0);
  row(1);
  stayAtEnd(list, end);
  list.scrollTop = 1100; // a tenth into the second
  list.dispatchEvent(new Event("scroll"));
  each = 1500;
  view.content = 3000;
  view.width = 200;
  resized();
  expect(list.scrollTop).toBe(1650);
});
