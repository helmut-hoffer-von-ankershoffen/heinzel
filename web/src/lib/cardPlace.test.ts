import { afterEach, expect, it } from "vitest";

import { holdCardPlace } from "@/lib/cardPlace";

afterEach(() => {
  document.body.replaceChildren();
});

const press = (repeat: boolean) => {
  const event = new KeyboardEvent("keydown", { key: "Enter", repeat, bubbles: true, cancelable: true });
  document.activeElement?.dispatchEvent(event);
  return event.defaultPrevented;
};

it("lets a held Enter close one card only: the next card's button waits until the key is let go", async () => {
  document.body.innerHTML = "<ul><li><button>one</button></li><li><button>two</button></li></ul>";
  const [first, second] = [...document.querySelectorAll("button")];
  first?.focus();
  holdCardPlace();
  first?.closest("li")?.remove();
  await Promise.resolve();
  expect(document.activeElement).toBe(second);
  expect(press(true)).toBe(true);
  expect(press(true)).toBe(true);
  document.activeElement?.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", bubbles: true }));
  expect(press(false)).toBe(false);
  expect(press(true)).toBe(false);
});
