import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { followPulls, HOLD_MS, inTheWay, POINT, REACH, SLOP, signAt, wayOf } from "./pullToRefresh";

let box: HTMLElement;
let region: HTMLElement;
let moved: number[];
let ended: boolean[];
let stop: () => void;
let ready: boolean;

/** jsdom has no `Touch`: an event with the fingers as the browser lists them. */
function touch(type: string, target: Element, fingers: [number, number][], at?: number): Event {
  const event = new Event(type, { bubbles: true, cancelable: true });
  const touches = fingers.map(([clientX, clientY], identifier) => ({ clientX, clientY, identifier, target }));
  Object.defineProperty(event, "touches", { value: type === "touchend" ? [] : touches });
  if (at !== undefined) Object.defineProperty(event, "timeStamp", { value: at });
  target.dispatchEvent(event);
  return event;
}

/** One finger from the middle of `target` by (`dx`, `dy`) in steps, as a hand does it. */
function pull(target: Element, dy: number, dx = 0, { steps = 8, end = true } = {}) {
  touch("touchstart", target, [[200, 100]]);
  for (let i = 1; i <= steps; i += 1) touch("touchmove", target, [[200 + (dx * i) / steps, 100 + (dy * i) / steps]]);
  if (end) touch("touchend", target, []);
}

const put = (html: string): HTMLElement => {
  region.innerHTML = html;
  return region.querySelector<HTMLElement>("[data-here]") ?? region;
};

const scrolls = (element: Element, size: Partial<Record<"scrollWidth" | "clientWidth" | "scrollTop", number>>) => {
  for (const [name, value] of Object.entries(size))
    Object.defineProperty(element, name, { value, configurable: true, writable: true });
};

beforeEach(() => {
  document.body.innerHTML = '<div id="box"><main id="page"><p data-here>Words</p></main></div>';
  box = document.getElementById("box") as HTMLElement;
  region = document.getElementById("page") as HTMLElement;
  [moved, ended, ready] = [[], [], true];
  stop = followPulls({
    region,
    box,
    ready: () => ready,
    onMove: (pulled) => moved.push(pulled),
    onEnd: (asked) => ended.push(asked),
  });
});
afterEach(() => {
  stop();
  vi.restoreAllMocks();
});

it("lets the sign follow less and less, never past its reach", () => {
  expect(signAt(-20)).toBe(0);
  expect(signAt(0)).toBe(0);
  const steps = [20, 60, POINT, 300, 5000].map(signAt);
  expect(steps).toEqual([...steps].sort((a, b) => a - b));
  expect(signAt(20)).toBeGreaterThan(12);
  expect(signAt(5000)).toBeLessThanOrEqual(REACH);
});

it.each([
  ["wait", 3, 4],
  ["down", 0, 12],
  ["down", 6, 14],
  ["other", 12, 12],
  ["other", 30, 14],
  ["other", 0, -12],
  ["other", 2, -40],
])("reads the first steps of a finger: %s (%d, %d)", (way, dx, dy) => {
  expect(wayOf(dx, dy)).toBe(way);
});

it("asks once when the finger lets go past the point", () => {
  pull(region, SLOP + POINT + 5);
  expect(moved.at(-1)).toBe(POINT + 5);
  expect(ended).toEqual([true]);
});

it("asks for nothing when it lets go before the point", () => {
  pull(region, SLOP + POINT - 5);
  expect(moved.length).toBeGreaterThan(0);
  expect(ended).toEqual([false]);
});

it("asks for nothing when the finger went back up", () => {
  pull(region, SLOP + POINT + 40, 0, { end: false });
  touch("touchmove", region, [[200, 90]]);
  touch("touchend", region, []);
  expect(moved.at(-1)).toBe(0);
  expect(ended).toEqual([false]);
});

it.each([
  ["up", -200, 0],
  ["sideways", 20, 200],
  ["mostly sideways", 90, 100],
])("is no pull when it goes %s", (_, dy, dx) => {
  pull(region, dy, dx);
  expect(moved).toEqual([]);
  expect(ended).toEqual([]);
});

it("is no pull with two fingers, nor once a second one comes", () => {
  touch("touchstart", region, [
    [100, 100],
    [200, 100],
  ]);
  touch("touchmove", region, [
    [100, 300],
    [200, 300],
  ]);
  touch("touchend", region, []);
  expect(moved).toEqual([]);

  pull(region, 200, 0, { end: false });
  touch("touchmove", region, [
    [200, 300],
    [260, 300],
  ]);
  touch("touchmove", region, [[200, 330]]);
  touch("touchend", region, []);
  expect(ended).toEqual([false]);
});

it("is no pull on a page that is scrolled down, and ends one when the page scrolls", () => {
  box.scrollTop = 40;
  pull(region, 200);
  expect(moved).toEqual([]);

  box.scrollTop = -30; // iOS: the page still springs back at its top
  pull(region, 200, 0, { end: false });
  expect(moved.length).toBeGreaterThan(0);
  box.scrollTop = 12;
  box.dispatchEvent(new Event("scroll"));
  touch("touchend", region, []);
  expect(ended).toEqual([false]);
});

it("is no pull after a long press, while a round runs, or when the page takes the finger itself", () => {
  touch("touchstart", region, [[200, 100]], 1000);
  touch("touchmove", region, [[200, 300]], 1001 + HOLD_MS);
  touch("touchend", region, []);
  ready = false;
  pull(region, 200);
  ready = true;
  const child = put("<p data-here>Drawn on</p>");
  child.addEventListener("touchmove", (event) => event.preventDefault());
  pull(child, 200);
  expect(moved).toEqual([]);
  expect(ended).toEqual([]);
});

it("ends a pull the system takes away without asking", () => {
  pull(region, 300, 0, { end: false });
  touch("touchcancel", region, []);
  expect(ended).toEqual([false]);
});

it("keeps the finger when what it stands on is drawn anew meanwhile", () => {
  const words = put("<p data-here>Words</p>");
  pull(words, SLOP + 40, 0, { end: false });
  words.remove();
  touch("touchmove", words, [[200, 100 + SLOP + POINT + 20]]);
  touch("touchend", words, []);
  expect(moved.at(-1)).toBe(POINT + 20);
  expect(ended).toEqual([true]);
});

it.each([
  ["a text field", "<input data-here>"],
  ["a long text field", "<textarea data-here></textarea>"],
  ["a choice", "<select data-here></select>"],
  ["an editable text", '<div contenteditable="true"><b data-here>Words</b></div>'],
  ["a slider", '<input type="range" data-here>'],
  ["a slider of its own", '<div role="slider"><i data-here></i></div>'],
  ["a canvas", "<canvas data-here></canvas>"],
  ["the graph", '<div class="react-flow"><i data-here></i></div>'],
  ["the terminal", '<div class="xterm"><i data-here></i></div>'],
  ["a page in the page", "<iframe data-here></iframe>"],
  ["a sheet", '<div role="dialog"><p data-here>Words</p></div>'],
  ["a menu", '<div role="menu"><p data-here>Words</p></div>'],
  ["something that takes every touch", '<div style="touch-action: none"><p data-here>Words</p></div>'],
  ["something that only goes sideways", '<div style="touch-action: pan-x"><p data-here>Words</p></div>'],
])("leaves the finger to %s", (_, html) => {
  pull(put(html), 200);
  expect(moved).toEqual([]);
});

it("takes a finger that begins on a button, a link or a checkbox", () => {
  for (const html of [
    "<button data-here>Go</button>",
    "<a href='#' data-here>Go</a>",
    "<input type=checkbox data-here>",
  ])
    expect(inTheWay(put(html), region)).toBe(false);
});

it("leaves the finger to a strip that goes sideways, but not to one whose content fits", () => {
  const words = put('<div style="overflow-x: auto"><p data-here>Words</p></div>');
  const strip = words.parentElement as HTMLElement;
  scrolls(strip, { scrollWidth: 300, clientWidth: 300 });
  expect(inTheWay(words, region)).toBe(false);
  scrolls(strip, { scrollWidth: 900, clientWidth: 300 });
  expect(inTheWay(words, region)).toBe(true);
});

it("leaves the finger to a list of its own that is scrolled down", () => {
  const words = put('<div style="overflow-y: auto"><p data-here>Words</p></div>');
  const list = words.parentElement as HTMLElement;
  expect(inTheWay(words, region)).toBe(false);
  list.scrollTop = 5;
  expect(inTheWay(words, region)).toBe(true);
});

it.each([
  ["an open dialog", "<dialog open></dialog>"],
  ["an open sheet", '<div role="dialog" aria-modal="true"></div>'],
  ["Point at it", "<div data-point></div>"],
])("does nothing under %s", (_, html) => {
  document.body.insertAdjacentHTML("beforeend", html);
  pull(region, 200);
  expect(moved).toEqual([]);
});

it("does work beside a dialog that is closed", () => {
  document.body.insertAdjacentHTML("beforeend", '<dialog aria-modal="true"></dialog>');
  pull(region, 200);
  expect(ended).toEqual([true]);
});

it("does nothing while the page is zoomed: the finger moves the picture", () => {
  vi.stubGlobal("visualViewport", { scale: 1.6 });
  pull(region, 200);
  vi.unstubAllGlobals();
  expect(moved).toEqual([]);
});

it("listens passively, so scrolling never waits for it, and stops when it is told", () => {
  stop();
  const add = vi.spyOn(EventTarget.prototype, "addEventListener");
  stop = followPulls({ region, box, ready: () => true, onMove: () => undefined, onEnd: (asked) => ended.push(asked) });
  pull(region, 200);
  expect(add.mock.calls.length).toBeGreaterThan(3);
  for (const [type, , options] of add.mock.calls) expect([type, options]).toEqual([type, { passive: true }]);
  stop();
  pull(region, 200);
  expect(ended).toEqual([true]);
});

it("asks the page for its measures once per pull, not on every move", () => {
  const styles = vi.spyOn(window, "getComputedStyle");
  touch("touchstart", region.querySelector("p") as Element, [[200, 100]]);
  touch("touchmove", region.querySelector("p") as Element, [[200, 130]]);
  const first = styles.mock.calls.length;
  for (let y = 131; y < 200; y += 1) touch("touchmove", region.querySelector("p") as Element, [[200, y]]);
  expect(first).toBe(1);
  expect(styles).toHaveBeenCalledTimes(first);
  touch("touchend", region, []);
});

it("counts every pull, also when the finger begins on the empty page itself", () => {
  const words = region.querySelector("p") as HTMLElement;
  for (const target of [region, region, words, region, words]) pull(target, POINT + 40);
  expect(ended).toEqual([true, true, true, true, true]);
  pull(region, 60);
  touch("touchstart", region, [[200, 100]]);
  touch("touchmove", region, [[200, 160]]);
  touch("touchcancel", region, []);
  pull(region, POINT + 40);
  expect(ended.slice(5)).toEqual([false, false, true]);
});
