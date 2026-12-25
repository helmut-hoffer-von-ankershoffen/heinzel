import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { pullAway } from "./pullAway";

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
