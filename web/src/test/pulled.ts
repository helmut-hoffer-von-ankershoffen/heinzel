// A hand for the tests: a press, a move and letting go, each half a tenth of a second after the last, so that no pull is a
// throw by chance. jsdom knows no pointer events of its own and no sizes.
import { act } from "@testing-library/react";

export type Kind = "touch" | "mouse";

export function hand() {
  let at = 0;
  const pointer = (type: string, target: Element, x: number, y = 100, kind: Kind = "touch") => {
    at += 50;
    const buttons = type === "pointerup" ? 0 : 1;
    const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, buttons });
    Object.defineProperties(event, {
      pointerId: { value: 1 },
      pointerType: { value: kind },
      timeStamp: { value: at },
    });
    act(() => {
      target.dispatchEvent(event);
    });
    return event;
  };
  /** Moves the clock: back for a throw, forth for a hand that rested. */
  const wait = (by: number) => {
    at += by;
  };
  /** From 200, 100 by so many pixels, at rest when it is let go; `held` looks at it before. */
  const pull = (target: Element, across: number, down = 0, more: { kind?: Kind; held?: () => void } = {}) => {
    pointer("pointerdown", target, 200, 100, more.kind);
    pointer("pointermove", target, 200 + across, 100 + down, more.kind);
    more.held?.();
    wait(200);
    pointer("pointerup", target, 200 + across, 100 + down, more.kind);
  };
  return { pointer, wait, pull };
}

export function sized(element: Element, sizes: Record<string, number>): void {
  for (const [name, value] of Object.entries(sizes))
    Object.defineProperty(element, name, { value, configurable: true });
}
