import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { hand, type Kind } from "@/test/pulled";
import { grabStrips } from "./grabStrips";
import { pullAway, pullCard } from "./pullAway";

describe("a menu that came in from the left", () => {
  const away = vi.fn();
  let menu: HTMLElement;
  let stop: () => void;
  let at = 0;
  const pointer = (type: string, target: Element, x: number, y = 100, more: object = {}, kind = "touch") => {
    at += 50; // slow enough that no pull is a flick by chance
    const event = new MouseEvent(type, {
      bubbles: true,
      cancelable: true,
      clientX: x,
      clientY: y,
      buttons: 1,
      ...more,
    });
    Object.defineProperties(event, {
      pointerId: { value: 1 },
      pointerType: { value: kind },
      timeStamp: { value: at },
    });
    target.dispatchEvent(event);
    return event;
  };
  const link = () => menu.querySelector("a") as HTMLElement;
  const shift = () => menu.style.transform;

  beforeEach(() => {
    away.mockReset();
    at = 0;
    vi.stubGlobal("matchMedia", () => ({ matches: true })); // less motion: it is gone or back at once
    document.body.innerHTML = `<div id="menu"><nav><a href="#x">Home</a><b draggable="true">Mark</b><input>
      <div id="strip" style="overflow-x: auto"><i>one</i></div></nav></div>`;
    menu = document.getElementById("menu") as HTMLElement;
    menu.getBoundingClientRect = () => ({ left: 0, right: 320, width: 320, top: 0, bottom: 800 }) as DOMRect;
    Object.defineProperty(menu, "offsetWidth", { value: 320 });
    const strip = document.getElementById("strip") as HTMLElement;
    Object.defineProperties(strip, { clientWidth: { value: 300 }, scrollWidth: { value: 900 } });
    stop = pullAway(menu, away);
  });
  afterEach(() => {
    stop();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("follows the finger to the left and goes when it is let go after a third of its width", () => {
    pointer("pointerdown", link(), 250);
    pointer("pointermove", link(), 200);
    expect(shift()).toBe("translateX(-50px)");
    pointer("pointermove", link(), 130);
    expect(shift()).toBe("translateX(-120px)");
    expect(away).not.toHaveBeenCalled();
    pointer("pointerup", link(), 130);
    expect(away).toHaveBeenCalledOnce();
    expect(shift()).toBe(""); // the next time it opens it stands in its place
  });

  it("springs back after a short, slow pull and never goes further in than its place", () => {
    pointer("pointerdown", link(), 200);
    pointer("pointermove", link(), 160);
    pointer("pointermove", link(), 260);
    expect(shift()).toBe("translateX(0px)");
    pointer("pointermove", link(), 170);
    pointer("pointerup", link(), 170);
    expect(away).not.toHaveBeenCalled();
    expect(shift()).toBe("");
  });

  it("goes after a short, quick flick", () => {
    pointer("pointerdown", link(), 250);
    pointer("pointermove", link(), 230);
    at -= 45;
    pointer("pointermove", link(), 200);
    at -= 45;
    pointer("pointerup", link(), 200);
    expect(away).toHaveBeenCalledOnce();
  });

  it("leaves scrolling up and down to the menu", () => {
    pointer("pointerdown", link(), 250, 400);
    pointer("pointermove", link(), 240, 340);
    pointer("pointermove", link(), 100, 300); // it was a scroll from its start
    expect(shift()).toBe("");
    pointer("pointerup", link(), 100, 300);
    expect(away).not.toHaveBeenCalled();
  });

  it("presses nothing at the end of a pull, but a press without one still does", async () => {
    const pressed = vi.fn((event: Event) => event.preventDefault());
    link().addEventListener("click", pressed);
    pointer("pointerdown", link(), 200);
    pointer("pointermove", link(), 150);
    pointer("pointerup", link(), 150);
    link().click();
    expect(pressed).not.toHaveBeenCalled();
    await new Promise((resolve) => setTimeout(resolve));
    pointer("pointerdown", link(), 200);
    pointer("pointermove", link(), 197);
    pointer("pointerup", link(), 197);
    link().click();
    expect(pressed).toHaveBeenCalledOnce();
  });

  it("springs back when the system takes the finger", () => {
    pointer("pointerdown", link(), 250);
    pointer("pointermove", link(), 60);
    pointer("pointercancel", link(), 60);
    expect(away).not.toHaveBeenCalled();
    expect(shift()).toBe("");
  });

  it("leaves a field and a row that scrolls sideways alone", () => {
    for (const target of [menu.querySelector("input"), menu.querySelector("i")] as HTMLElement[]) {
      pointer("pointerdown", target, 250);
      pointer("pointermove", target, 100);
      expect(shift()).toBe("");
      pointer("pointerup", target, 100);
    }
    expect(away).not.toHaveBeenCalled();
  });

  it("is pulled by a bookmark with a finger, while the mouse moves the bookmark itself", () => {
    const mark = menu.querySelector("b") as HTMLElement;
    pointer("pointerdown", mark, 250);
    pointer("pointermove", mark, 200);
    expect(shift()).toBe("translateX(-50px)");
    pointer("pointercancel", mark, 200);
    pointer("pointerdown", mark, 250, 100, {}, "mouse");
    pointer("pointermove", mark, 200, 100, {}, "mouse");
    expect(shift()).toBe("");
  });

  it("leaves a grip alone that keeps the finger for itself", () => {
    const grip = link();
    const real = getComputedStyle;
    vi.stubGlobal("getComputedStyle", (element: Element) =>
      element === grip ? { ...real(element), touchAction: "none" } : real(element),
    );
    pointer("pointerdown", grip, 250);
    pointer("pointermove", grip, 100);
    expect(shift()).toBe("");
  });

  it("follows the mouse too, and a link is not dragged away meanwhile", () => {
    pointer("pointerdown", link(), 250, 100, {}, "mouse");
    const drag = new Event("dragstart", { bubbles: true, cancelable: true });
    link().dispatchEvent(drag);
    expect(drag.defaultPrevented).toBe(true);
    pointer("pointermove", link(), 100, 100, {}, "mouse");
    pointer("pointerup", link(), 100, 100, {}, "mouse");
    expect(away).toHaveBeenCalledOnce();
  });

  it("glides out before it closes where motion is welcome", () => {
    vi.useFakeTimers();
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    pointer("pointerdown", link(), 250);
    pointer("pointermove", link(), 60);
    pointer("pointerup", link(), 60);
    expect(shift()).toBe("translateX(-100%)");
    expect(away).not.toHaveBeenCalled();
    vi.runAllTimers();
    expect(away).toHaveBeenCalledOnce();
    expect(shift()).toBe("");
  });
});

describe("a card on Today", () => {
  const away = vi.fn((): unknown => undefined);
  let card: HTMLElement;
  let stop: () => void;
  let { pointer, wait, pull } = hand();
  const words = () => card.querySelector("p") as HTMLElement;
  const shift = () => card.style.transform;
  const setUp = (goes: (() => unknown) | null) => {
    stop?.();
    stop = pullCard(card, goes);
  };

  beforeEach(() => {
    away.mockReset();
    ({ pointer, wait, pull } = hand());
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    document.body.innerHTML = `<ul><li id="card"><p>Two books are due</p><button><svg></svg></button><a href="#x">Read</a>
      <div id="strip" style="overflow-x: auto; scroll-snap-type: x mandatory"><i>one</i><i>two</i></div>
      <div id="table" style="overflow-x: auto"><b>wide</b></div></li></ul>`;
    card = document.getElementById("card") as HTMLElement;
    Object.defineProperty(card, "offsetWidth", { value: 300 });
    for (const id of ["strip", "table"])
      Object.defineProperties(document.getElementById(id), {
        clientWidth: { value: 280 },
        scrollWidth: { value: 560 },
      });
    setUp(away);
  });
  afterEach(() => {
    stop();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("comes along from eight pixels on, to either side, and goes after a third of its width", () => {
    pointer("pointerdown", words(), 200);
    pointer("pointermove", words(), 207);
    expect(shift()).toBe("");
    pointer("pointermove", words(), 210);
    expect(shift()).toBe("translateX(10px)");
    pointer("pointermove", words(), 150);
    expect(shift()).toBe("translateX(-50px)");
    pointer("pointercancel", words(), 150);
    expect(shift()).toBe("");
    pull(words(), 95);
    expect(away).not.toHaveBeenCalled();
    pull(words(), 105);
    expect(away).toHaveBeenCalledOnce();
    setUp(away);
    pull(words(), -105);
    expect(away).toHaveBeenCalledTimes(2);
  });

  it("is not lost by a mouse that is beside it with its first move", () => {
    pointer("pointerdown", words(), 200, 100, "mouse");
    pointer("pointermove", document.body, 380, 100, "mouse");
    expect(shift()).toBe("translateX(180px)");
    wait(200);
    pointer("pointerup", document.body, 380, 100, "mouse");
    expect(away).toHaveBeenCalledOnce();
    setUp(away);
    pointer("pointerdown", words(), 200, 100, "mouse");
    pointer("pointerup", document.body, 203, 100, "mouse");
    pointer("pointermove", document.body, 380, 100, "mouse"); // the press is over
    expect(shift()).toBe("");
  });

  /** Quick steps to these places from 200, 100, and let go at once. */
  const throws = (target: Element, kind: Kind, ...places: [x: number, y: number][]) => {
    pointer("pointerdown", target, 200, 100, kind);
    for (const [x, y] of places) {
      wait(-40);
      pointer("pointermove", target, x, y, kind);
    }
    wait(-45);
    pointer("pointerup", target, ...(places.at(-1) ?? [200, 100]), kind);
  };

  it.each(["strip", "table"])("stays after one flick too many at the end of a %s, however long", (id) => {
    const box = document.getElementById(id) as HTMLElement;
    const inside = box.firstElementChild as Element;
    box.scrollLeft = 280;
    throws(inside, "touch", [185, 100], [160, 100], [130, 100]);
    throws(inside, "touch", [150, 100], [90, 100], [40, 100]);
    expect(away).not.toHaveBeenCalled();
    expect(shift()).toBe("");
    pull(inside, -110); // without haste, and past a third
    expect(away).toHaveBeenCalledOnce();
  });

  it("stays when a quick scroll begins a little sideways", () => {
    throws(words(), "touch", [190, 97], [183, 40], [174, -60], [165, -170]);
    expect(away).not.toHaveBeenCalled();
  });

  it("stays when the mouse wanders as it presses, and goes when the mouse throws it", () => {
    throws(words(), "mouse", [185, 100], [170, 100]);
    expect(away).not.toHaveBeenCalled();
    throws(words(), "mouse", [180, 100], [140, 100]);
    expect(away).toHaveBeenCalledOnce();
  });

  it("is in its place again when the end of a pull was never heard", () => {
    pointer("pointerdown", words(), 200);
    pointer("pointermove", words(), 140);
    expect(shift()).toBe("translateX(-60px)");
    pointer("pointerdown", words(), 200);
    expect(shift()).toBe("");
    expect(card).not.toHaveAttribute("data-pulled");
  });

  it("goes when it is thrown, not by a jerk, and a throw back to its place keeps it", () => {
    const flick = (...places: number[]) => throws(words(), "touch", ...places.map((x): [number, number] => [x, 100]));
    flick(190, 182);
    expect(away).not.toHaveBeenCalled();
    pointer("pointerdown", words(), 200);
    pointer("pointermove", words(), 20); // far out, and after a while
    wait(150);
    pointer("pointermove", words(), 60); // quickly back again
    wait(-40);
    pointer("pointermove", words(), 100);
    wait(-45);
    pointer("pointerup", words(), 100); // still a third out
    expect(away).not.toHaveBeenCalled();
    flick(220, 240);
    expect(away).toHaveBeenCalledOnce();
  });

  it.each(["done", "refused"])(
    "starts nothing once it is off the page, also when its wait ends later: %s",
    async (how) => {
      vi.useFakeTimers();
      let end = () => {};
      setUp(() => new Promise<void>((done, refused) => (end = how === "done" ? done : () => refused(new Error("no")))));
      pull(words(), 150);
      stop();
      const before = vi.getTimerCount();
      vi.stubGlobal("matchMedia", () => ({ matches: false })); // a way back would take its time
      end();
      for (let turn = 0; turn < 5; turn++) await Promise.resolve();
      expect(vi.getTimerCount()).toBe(before);
      expect(shift()).toBe("");
    },
  );

  it("is not pulled by a button or a link, and a scroll stays a scroll", () => {
    for (const target of card.querySelectorAll("svg, a")) pull(target, 200);
    pointer("pointerdown", words(), 200, 100);
    pointer("pointermove", words(), 203, 140);
    pointer("pointermove", words(), 20, 140);
    expect(shift()).toBe("");
    pointer("pointerup", words(), 20, 140);
    expect(away).not.toHaveBeenCalled();
  });

  it("lets a strip inside go first and comes along only at its end, with a finger and the mouse", () => {
    const stopStrips = grabStrips();
    const strip = document.getElementById("strip") as HTMLElement;
    strip.scrollTo = (() => {}) as typeof strip.scrollTo;
    const page = strip.querySelector("i") as HTMLElement;
    for (const kind of ["touch", "mouse"] as const) {
      strip.scrollLeft = 0;
      pull(page, -200, 0, { kind }); // on to its second page
      expect(away).not.toHaveBeenCalled();
      strip.scrollLeft = 270;
      pointer("pointerdown", page, 200, 100, kind);
      pointer("pointermove", page, 180, 100, kind);
      strip.scrollLeft = 280; // it reached its end in the middle of the pull: that stays the strip's
      pointer("pointermove", page, 20, 100, kind);
      expect(shift()).toBe("");
      pointer("pointerup", page, 20, 100, kind);
    }
    strip.scrollLeft = 280;
    pull(page, -200);
    expect(away).toHaveBeenCalledTimes(1);
    setUp(away);
    pull(page, -200, 0, { kind: "mouse" });
    expect(away).toHaveBeenCalledTimes(2);
    expect(strip.style.cursor).toBe("");
    stopStrips();
  });

  it("marks no text when the mouse pulls, up or down as well; a double click does", () => {
    const marks = () => {
      const event = new Event("selectstart", { bubbles: true, cancelable: true });
      words().dispatchEvent(event);
      return !event.defaultPrevented;
    };
    const mouse = (type: string, x: number, y: number) => pointer(type, words(), x, y, "mouse");
    mouse("pointerdown", 200, 100);
    expect(marks()).toBe(false);
    mouse("pointermove", 200, 160);
    expect(marks()).toBe(false);
    mouse("pointerup", 200, 160);
    mouse("pointerdown", 200, 100);
    words().dispatchEvent(new MouseEvent("mousedown", { bubbles: true, detail: 2 }));
    expect(marks()).toBe(true);
    mouse("pointermove", 300, 100);
    expect(shift()).toBe("");
    mouse("pointerup", 300, 100);
  });

  it("leaves the finger to the words it was held on", () => {
    let marked = "";
    vi.stubGlobal("getSelection", () => ({ toString: () => marked, removeAllRanges: () => {} }));
    pointer("pointerdown", words(), 200);
    marked = "books";
    pointer("pointermove", words(), 80);
    expect(shift()).toBe("");
  });

  it("only comes back while it waits for a yes or a no", () => {
    setUp(null);
    expect(card.dataset.pulls).toBe("back");
    pointer("pointerdown", words(), 200);
    pointer("pointermove", words(), 0);
    expect(shift()).toBe("translateX(-200px)");
    wait(200);
    pointer("pointerup", words(), 0);
    expect(shift()).toBe("");
  });

  it("leaves the mouse to its words when it would only come back", () => {
    setUp(null);
    const stopStrips = grabStrips();
    const strip = document.getElementById("strip") as HTMLElement;
    const page = strip.querySelector("i") as HTMLElement;
    strip.scrollTo = (() => {}) as typeof strip.scrollTo;
    pointer("pointerdown", words(), 200, 100, "mouse");
    const marks = new Event("selectstart", { bubbles: true, cancelable: true });
    words().dispatchEvent(marks);
    expect(marks.defaultPrevented).toBe(false);
    pointer("pointermove", words(), 60, 100, "mouse");
    expect(shift()).toBe("");
    pointer("pointerup", words(), 60, 100, "mouse");
    // Its pages turn as on any page, and at their end the mouse still has them, or it would mark what is on them.
    strip.scrollLeft = 280;
    pointer("pointerdown", page, 200, 100, "mouse");
    pointer("pointermove", page, 60, 100, "mouse");
    expect(shift()).toBe("");
    expect(strip.style.cursor).toBe("grabbing");
    pointer("pointerup", page, 60, 100, "mouse");
    stopStrips();
  });

  it("stays out of sight until it is gone, and comes back when it could not go", async () => {
    vi.useFakeTimers();
    let refuse = (_: Error) => {};
    away.mockImplementation(
      () =>
        new Promise((_, no) => {
          refuse = no;
        }),
    );
    pull(words(), -200);
    await vi.advanceTimersByTimeAsync(5000);
    expect(shift()).toBe("translateX(-100%)");
    expect(card.style.opacity).toBe("0");
    expect(card.style.pointerEvents).toBe("none"); // the X of its neighbour lies under it
    pull(words(), -200);
    expect(away).toHaveBeenCalledOnce();
    refuse(new Error("not now"));
    await vi.advanceTimersByTimeAsync(0);
    expect(shift()).toBe("");
    expect(card.style.opacity).toBe("");
    expect(card.style.pointerEvents).toBe("");
  });

  it("puts a second finger's zoom before the pull, also beside the card", () => {
    const beside = document.body;
    pointer("pointerdown", words(), 200);
    pointer("pointermove", words(), 60);
    const second = new MouseEvent("pointerdown", { bubbles: true, clientX: 250, clientY: 200, buttons: 1 });
    Object.defineProperties(second, { pointerId: { value: 2 }, isPrimary: { value: false } });
    beside.dispatchEvent(second);
    expect(shift()).toBe("");
    pointer("pointermove", words(), 20);
    pointer("pointerup", words(), 20);
    expect(away).not.toHaveBeenCalled();
  });
});
