import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { grabStrips, settlesOn, speedOf } from "./grabStrips";

const PAGES = [0, 300, 600];
const pull = (from: number, to: number, speed = 0) => settlesOn(PAGES, { from, to, speed, width: 300 });

describe("where a pull settles", () => {
  it("turns the page after a sixth of it, in the direction of the pull", () => {
    expect(pull(0, 50)).toBe(300);
    expect(pull(300, 250)).toBe(0);
  });

  it("springs back after less", () => {
    expect(pull(0, 40)).toBe(0);
    expect(pull(300, 330)).toBe(300);
  });

  it("turns after a short flick, but not when the flick goes back", () => {
    expect(pull(0, 20, 0.6)).toBe(300);
    expect(pull(0, 20, -0.6)).toBe(0);
  });

  it("stays on the last page and goes as far as it was pulled", () => {
    expect(pull(600, 600, 1)).toBe(600);
    expect(pull(0, 590)).toBe(600);
  });
});

describe("how quick a pull was", () => {
  it("counts the last stretch, so one late event hides no flick", () => {
    const trail = [
      { x: 200, at: 0 },
      { x: 160, at: 40 },
      { x: 158, at: 60 },
    ];
    expect(speedOf(trail, 70)).toBeCloseTo(0.7);
  });

  it("is nothing after a rest, and for a press alone", () => {
    expect(
      speedOf(
        [
          { x: 200, at: 0 },
          { x: 100, at: 20 },
        ],
        150,
      ),
    ).toBe(0);
    expect(speedOf([{ x: 200, at: 0 }], 10)).toBe(0);
  });

  it("is a flick when all of it falls into one millisecond, as WebKit counts", () => {
    const trail = [
      { x: 200, at: 40 },
      { x: 150, at: 40 },
    ];
    expect(speedOf(trail, 42)).toBe(50);
  });
});

describe("a strip pulled with the mouse", () => {
  let strip: HTMLElement;
  let stop: () => void;
  const pointer = (type: string, target: Element, x: number, y = 10, more: object = {}) => {
    const event = new MouseEvent(type, {
      bubbles: true,
      cancelable: true,
      clientX: x,
      clientY: y,
      buttons: 1,
      ...more,
    });
    Object.defineProperties(event, { pointerId: { value: 1 }, pointerType: { value: "mouse", configurable: true } });
    target.dispatchEvent(event);
    return event;
  };

  beforeEach(() => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    document.body.innerHTML = `<div id="strip" style="overflow-x: auto; scroll-snap-type: x mandatory">
      <div><button>Open</button><input></div><div>two</div><div>three</div></div>`;
    strip = document.getElementById("strip") as HTMLElement;
    Object.defineProperties(strip, { clientWidth: { value: 300 }, scrollWidth: { value: 900 } });
    strip.scrollTo = ((to: ScrollToOptions) => {
      strip.scrollLeft = to.left ?? 0;
    }) as typeof strip.scrollTo;
    [...strip.children].forEach((page, i) => {
      page.getBoundingClientRect = () => ({ left: i * 300 - strip.scrollLeft }) as DOMRect;
    });
    stop = grabStrips();
  });
  afterEach(() => {
    stop();
    vi.unstubAllGlobals();
    document.body.innerHTML = "";
  });
  const button = () => strip.querySelector("button") as HTMLButtonElement;

  it("follows the pointer, settles on the next page and gives back what the strip had set", () => {
    pointer("pointerdown", button(), 200);
    pointer("pointermove", button(), 120);
    expect(strip.scrollLeft).toBe(80);
    expect(strip.style.getPropertyValue("scroll-snap-type")).toBe("none");
    pointer("pointerup", button(), 120);
    expect(strip.scrollLeft).toBe(300);
    expect(strip.style.getPropertyValue("scroll-snap-type")).toBe("x mandatory");
    expect(strip.style.cursor).toBe("");
  });

  it("reaches its page although the glide never begins, and at once when the person goes on", () => {
    vi.useFakeTimers();
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    const jump = strip.scrollTo;
    strip.scrollTo = ((to: ScrollToOptions) => {
      if (to.behavior !== "smooth") (jump as (to: ScrollToOptions) => void).call(strip, to);
    }) as typeof strip.scrollTo;
    const pullOn = () => {
      pointer("pointerdown", button(), 200);
      pointer("pointermove", button(), 120);
      pointer("pointerup", button(), 120);
    };
    pullOn();
    expect(strip.scrollLeft).toBe(80);
    vi.runAllTimers();
    expect(strip.scrollLeft).toBe(300);
    expect(strip.style.getPropertyValue("scroll-snap-type")).toBe("x mandatory");
    pullOn();
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight" }));
    expect(strip.scrollLeft).toBe(600);
    vi.useRealTimers();
  });

  it("presses nothing when a pull ends on a button, and still lets a click press it", () => {
    const pressed = vi.fn();
    button().addEventListener("click", pressed);
    pointer("pointerdown", button(), 200);
    pointer("pointermove", button(), 120);
    pointer("pointerup", button(), 120);
    button().click();
    expect(pressed).not.toHaveBeenCalled();
    pointer("pointerdown", button(), 200);
    pointer("pointermove", button(), 202);
    pointer("pointerup", button(), 202);
    button().click();
    expect(pressed).toHaveBeenCalledOnce();
  });

  it.each([
    ["an upward pull", () => pointer("pointermove", button(), 190, 90)],
    ["a double click", () => pointer("mousedown", button(), 200, 10, { detail: 2 })],
  ])("leaves %s to the text", (_name, then) => {
    pointer("pointerdown", button(), 200);
    then();
    pointer("pointermove", button(), 100);
    expect(strip.scrollLeft).toBe(0);
  });

  it("takes a second pull right after the first, which the browser counts as a double click", () => {
    for (const goal of [300, 600]) {
      pointer("pointerdown", button(), 200);
      pointer("mousedown", button(), 200, 10, { detail: goal / 300 });
      pointer("pointermove", button(), 120);
      pointer("pointerup", button(), 120);
      expect(strip.scrollLeft).toBe(goal);
    }
  });

  it("stays with the pointer although the browser scrolls it by itself, and is free again afterwards", () => {
    const scrolled = (left: number) => {
      strip.scrollLeft = left;
      strip.dispatchEvent(new Event("scroll"));
      return strip.scrollLeft;
    };
    strip.scrollLeft = 600;
    pointer("pointerdown", strip, 100);
    expect(scrolled(610)).toBe(610); // only a press so far
    pointer("pointermove", strip, 360);
    expect(scrolled(600)).toBe(340);
    strip.scrollLeft = 600; // no scroll event came before the button did
    pointer("pointerup", strip, 360);
    expect(strip.scrollLeft).toBe(300);
    expect(scrolled(420)).toBe(420);
  });

  it("leaves a finger, a text field and a strip that does not snap alone", () => {
    const finger = new MouseEvent("pointerdown", { bubbles: true, clientX: 200, buttons: 1 });
    Object.defineProperties(finger, { pointerId: { value: 1 }, pointerType: { value: "touch" } });
    button().dispatchEvent(finger);
    pointer("pointermove", button(), 100);
    pointer("pointerdown", strip.querySelector("input") as Element, 200);
    pointer("pointermove", button(), 100);
    strip.style.removeProperty("scroll-snap-type");
    pointer("pointerdown", button(), 200);
    pointer("pointermove", button(), 100);
    expect(strip.scrollLeft).toBe(0);
  });

  it("lets go where the button came up outside the window, and drags no link away meanwhile", () => {
    pointer("pointerdown", button(), 200);
    expect(pointer("dragstart", button(), 201).defaultPrevented).toBe(true);
    pointer("pointermove", button(), 100);
    pointer("pointermove", button(), 60, 10, { buttons: 0 });
    expect(strip.scrollLeft).toBe(300);
    pointer("pointermove", button(), 10);
    expect(strip.scrollLeft).toBe(300);
    expect(pointer("dragstart", button(), 201).defaultPrevented).toBe(false);
  });
});
