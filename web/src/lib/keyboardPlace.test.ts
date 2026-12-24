import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { keepPlace } from "./keyboardPlace";

let resized: () => void;
let frames: (() => void)[] = [];
beforeEach(() => {
  frames = [];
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
  vi.stubGlobal("requestAnimationFrame", (callback: () => void) => frames.push(callback));
  vi.stubGlobal("cancelAnimationFrame", (id: number) => {
    frames[id - 1] = () => {};
  });
});
afterEach(() => {
  document.body.replaceChildren();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** The phone workspace: the page fills the room or is as tall as what is on it, and the panel stands under it. */
function workspace({ width = 750, height = 286, page: content = 265, panel: tall = 1000 } = {}) {
  const box = document.createElement("div");
  const page = document.createElement("div");
  const panel = document.createElement("section");
  const field = document.createElement("textarea");
  const search = document.createElement("input");
  page.append(search);
  panel.append(field);
  box.append(page, panel);
  document.body.append(box);
  let top = 0;
  const pageHeight = () => Math.max(content, height);
  const panelHeight = () => Math.min(tall, height);
  const cut = (value: number) => Math.max(0, Math.min(value, pageHeight() + panelHeight() - height));
  const define = (element: HTMLElement, name: string, get: () => number, set?: (value: number) => void) =>
    Object.defineProperty(element, name, { get, set });
  define(box, "clientWidth", () => width);
  define(box, "clientHeight", () => height);
  define(box, "scrollHeight", () => pageHeight() + panelHeight());
  define(panel, "offsetTop", pageHeight);
  define(panel, "offsetHeight", panelHeight);
  define(
    box,
    "scrollTop",
    () => cut(top),
    (value) => {
      top = cut(value);
    },
  );
  const scroll = (value: number) => {
    box.scrollTop = value;
    box.dispatchEvent(new Event("scroll"));
  };
  /** Two frames later the browser has said all it has to say about the last change. */
  const rest = () => {
    for (let count = 0; count < 2; count += 1) for (const frame of frames.splice(0)) frame();
  };
  return {
    box,
    field,
    search,
    scroll,
    rest,
    /**
     * The room changes, the browser cuts the position, and the field may be brought into view. `unseen`: that scroll
     * is told before the new size is.
     */
    room: (next: { width?: number; height?: number }, shown?: number, unseen = false) => {
      width = next.width ?? width;
      height = next.height ?? height;
      top = cut(top);
      if (!unseen) resized();
      scroll(shown ?? box.scrollTop);
      if (unseen) resized();
      rest();
    },
    grow: (by: number) => {
      content += by;
      resized();
    },
    stop: keepPlace(box, { page, panel }),
  };
}

it("shows the panel as before when the keyboard goes, in one step or two", () => {
  const view = workspace();
  view.scroll(286);
  view.field.focus();
  view.room({ height: 114 });
  expect(view.box.scrollTop).toBe(265); // the page above is shorter now, and the browser cut the position
  view.field.blur();
  view.room({ height: 242 });
  view.room({ height: 286 });
  expect(view.box.scrollTop).toBe(286);
  view.stop();
});

it("puts back a place between the page and the panel, however the field was brought into view", () => {
  const view = workspace({ height: 682, width: 402, page: 410, panel: 618 });
  view.scroll(500);
  view.field.focus();
  window.dispatchEvent(new Event("resize"));
  view.scroll(512); // the field is brought into view a frame before the box gets smaller
  view.room({ height: 320 }, 398);
  view.field.blur();
  view.room({ height: 648 });
  view.room({ height: 682 });
  expect(view.box.scrollTop).toBe(500);
  // And the next time too.
  view.search.focus();
  view.room({ height: 320 }, 60);
  view.room({ height: 682 });
  expect(view.box.scrollTop).toBe(500);
  view.stop();
});

it("puts back the page's own place, with no panel in view", () => {
  const view = workspace({ page: 1200 });
  view.scroll(40);
  view.search.focus();
  view.room({ height: 114 }, 180);
  view.search.blur();
  view.room({ height: 286 });
  expect(view.box.scrollTop).toBe(40);
  view.stop();
});

it("keeps the panel in place when the page above it grew while somebody wrote", () => {
  const view = workspace({ page: 1000 });
  view.scroll(900);
  view.field.focus();
  view.room({ height: 114 }, 1000);
  view.grow(200);
  view.field.blur();
  view.room({ height: 286 });
  expect(view.box.scrollTop).toBe(1100);
  view.stop();
});

it("starts anew after typing in landscape, where the bars go before the keyboard has come", () => {
  const view = workspace({ page: 1000 });
  const type = () => {
    view.field.focus();
    for (const height of [382, 114]) view.room({ height });
    view.field.blur();
    for (const height of [18, 242, 286]) view.room({ height });
  };
  view.scroll(900);
  type();
  expect(view.box.scrollTop).toBe(900);
  view.grow(50); // the page above loads something, and the browser leaves the position alone
  type();
  expect(view.box.scrollTop).toBe(900);
  view.stop();
});

it("stays where the person scrolled to while the keyboard was open", () => {
  const view = workspace();
  view.scroll(286);
  view.field.focus();
  view.room({ height: 114 });
  view.scroll(0);
  view.field.blur();
  view.room({ height: 286 });
  expect(view.box.scrollTop).toBe(0);
  view.stop();
});

it.each(["touchmove", "wheel"])("leaves the page to the person who moves it while the keyboard goes: %s", (hand) => {
  let now = 1000;
  vi.spyOn(performance, "now").mockImplementation(() => now);
  const view = workspace({ height: 682, width: 402, page: 410, panel: 618 });
  const move = (to: number) => {
    now += 16;
    view.box.firstElementChild?.dispatchEvent(new Event(hand, { bubbles: true }));
    view.scroll(to);
  };
  view.scroll(618);
  view.field.focus();
  view.room({ height: 320 }, 410);
  view.field.blur();
  move(350);
  view.room({ height: 648 });
  expect(view.box.scrollTop).toBe(350);
  for (const to of [290, 230]) {
    now += 150; // the finger is gone, and the page runs on
    view.scroll(to);
  }
  view.room({ height: 682 });
  expect(view.box.scrollTop).toBe(230);
  // Into the field right after a scroll: the next keyboard changes nothing.
  move(500);
  view.field.focus();
  view.room({ height: 320 }, 398);
  view.field.blur();
  view.box.firstElementChild?.dispatchEvent(new Event(hand, { bubbles: true })); // moves the chat's own list only
  view.room({ height: 648 });
  view.room({ height: 682 });
  expect(view.box.scrollTop).toBe(500);
  view.stop();
});

it("does not take the field's own way into view for the person's, whatever a finger touched just before", () => {
  vi.spyOn(performance, "now").mockReturnValue(1000); // all of it within the same moment
  const view = workspace({ height: 682, width: 402, page: 410, panel: 618 });
  const drag = () => view.field.dispatchEvent(new Event("touchmove", { bubbles: true })); // in the chat's own list
  view.scroll(594);
  view.field.focus();
  drag();
  view.room({ height: 320 }, 398);
  view.field.blur();
  view.room({ height: 648 });
  view.room({ height: 682 });
  expect(view.box.scrollTop).toBe(594);
  // The scroll may be told before the box's new size is, and it may come a frame before the box gets smaller.
  for (const early of [false, true]) {
    view.field.focus();
    drag();
    if (early) {
      window.dispatchEvent(new Event("resize"));
      view.scroll(606);
    }
    view.room({ height: 320 }, 398, !early);
    view.field.blur();
    view.room({ height: 648 });
    view.room({ height: 682 });
    expect(view.box.scrollTop).toBe(594);
  }
  view.stop();
});

it("knows when a scroll is over: then the page goes back to its place again", () => {
  let now = 1000;
  vi.spyOn(performance, "now").mockImplementation(() => now);
  const view = workspace({ height: 682, width: 402, page: 410, panel: 618 });
  view.field.focus();
  view.room({ height: 320 }, 398);
  view.box.firstElementChild?.dispatchEvent(new Event("touchmove", { bubbles: true }));
  view.scroll(410); // to the chat, by hand, with the keyboard open
  now += 250;
  view.field.blur();
  view.room({ height: 648 });
  view.room({ height: 682 });
  expect(view.box.scrollTop).toBe(618);
  view.stop();
});

it("leaves the field in view while the keyboard is open, and when only its height changes", () => {
  const view = workspace({ page: 1000 });
  view.scroll(1000);
  view.field.focus();
  view.room({ height: 114 }, 960);
  view.room({ height: 130 }, 960);
  expect(view.box.scrollTop).toBe(960);
  view.stop();
});

it("shows the panel written in after the device was turned with the keyboard open", () => {
  const view = workspace({ height: 682, width: 402, page: 410, panel: 618 });
  view.scroll(600); // a little above the panel's end
  view.field.focus();
  view.room({ height: 320 }, 398);
  view.room({ width: 750, height: 114 }, 350);
  view.field.blur();
  view.room({ height: 242 });
  view.room({ height: 286 });
  expect(view.box.scrollTop).toBe(410);
  view.stop();
});

it("does the same when the key that hides the keyboard leaves the focus in the field", () => {
  const view = workspace({ height: 682, width: 402, page: 410, panel: 618 });
  view.scroll(600);
  view.field.focus();
  view.room({ height: 320 }, 398);
  view.room({ height: 682 });
  expect(view.box.scrollTop).toBe(600);
  view.room({ height: 320 }, 398);
  view.room({ width: 750, height: 114 }, 350);
  view.room({ height: 286 });
  expect(view.box.scrollTop).toBe(410);
  view.stop();
});

it("stays at the panel through a turn without a keyboard, and leaves any other place to the browser", () => {
  const view = workspace();
  view.scroll(286);
  view.room({ width: 402, height: 682 });
  expect(view.box.scrollTop).toBe(682);
  view.scroll(300);
  view.room({ width: 750, height: 286 });
  expect(view.box.scrollTop).toBe(286); // cut by the browser alone
  view.scroll(100);
  view.room({ height: 300 });
  expect(view.box.scrollTop).toBe(100);
  view.stop();
});

it("leaves the page to a drag in the very frames in which the keyboard goes", () => {
  const view = workspace({ height: 682, width: 402, page: 410, panel: 618 });
  view.scroll(594);
  view.field.focus();
  view.room({ height: 320 }, 398);
  view.field.blur();
  view.room({ height: 648 });
  window.dispatchEvent(new Event("resize")); // the last step begins: two frames in which nothing has settled
  view.box.firstElementChild?.dispatchEvent(new Event("touchmove", { bubbles: true }));
  view.scroll(500);
  view.room({ height: 682 });
  expect(view.box.scrollTop).toBe(500);
  view.stop();
});

it("does nothing once stopped", () => {
  const view = workspace();
  view.scroll(286);
  view.field.focus();
  view.room({ height: 114 });
  view.stop();
  view.scroll(50);
  expect(view.box.scrollTop).toBe(50);
});
