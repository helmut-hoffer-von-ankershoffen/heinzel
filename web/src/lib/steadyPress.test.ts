// A finger never presses a button that has just come under it.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { LOOK_MS, RESTS, RESTS_MS, steadyPress } from "./steadyPress";

let stop = () => {};
let top = 500;
let scrolled = 0;
const pressed = vi.fn();
beforeEach(() => {
  vi.useFakeTimers();
  [top, scrolled] = [500, 0];
  pressed.mockClear();
  stop = steadyPress();
});
afterEach(() => {
  stop();
  document.body.replaceChildren();
  vi.useRealTimers();
});

/** A question with one button at `top`, in a list that scrolls. */
async function question() {
  const [list, card, yes] = [
    document.createElement("div"),
    document.createElement("section"),
    document.createElement("button"),
  ];
  list.style.overflowY = "auto";
  Object.defineProperty(list, "scrollTop", { get: () => scrolled });
  card.setAttribute("data-asks-you", "");
  yes.getBoundingClientRect = () => new DOMRect(20, top - scrolled, 80, 44);
  yes.addEventListener("click", pressed);
  card.append(yes);
  list.append(card);
  document.body.append(list);
  await vi.advanceTimersByTimeAsync(0);
  return yes;
}
/** `detail` is 1 for a finger or a mouse, and 0 for a key or a screen reader. */
const click = (button: Element, detail = 1) =>
  button.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, detail }));
const later = (ms: number) => vi.advanceTimersByTimeAsync(ms);

it("rests a button that has just come, and one that has just moved", async () => {
  const yes = await question();
  click(yes);
  await later(RESTS_MS - 50);
  click(yes);
  expect(pressed).not.toHaveBeenCalled();
  await later(50);
  click(yes);
  expect(pressed).toHaveBeenCalledTimes(1);
  top = 300; // another question above it was answered
  click(yes);
  await later(LOOK_MS);
  click(yes);
  expect(pressed).toHaveBeenCalledTimes(1);
  await later(RESTS_MS);
  click(yes);
  expect(pressed).toHaveBeenCalledTimes(2);
});

it("takes a press while an answer grows above and the chat holds the card where it is", async () => {
  const yes = await question();
  const holds = new MutationObserver(() => {
    scrolled = top - 500;
  });
  holds.observe(document.body, { childList: true, subtree: true });
  for (let line = 0; line < 20; line++) {
    top += 22;
    yes.closest("div")?.prepend(document.createElement("p"));
    await later(60);
  }
  holds.disconnect();
  click(yes);
  expect(pressed).toHaveBeenCalledTimes(1);
});

it("shows that a button takes no press yet, each time it comes to stand somewhere else", async () => {
  const yes = await question();
  await later(100);
  expect(yes).toHaveAttribute(RESTS);
  await later(RESTS_MS);
  expect(yes).not.toHaveAttribute(RESTS);
  top = 300;
  click(yes); // before the next look: the press itself finds out, and shows it
  expect(pressed).not.toHaveBeenCalled();
  expect(yes).toHaveAttribute(RESTS);
  await later(RESTS_MS + LOOK_MS);
  expect(yes).not.toHaveAttribute(RESTS);
  click(yes);
  expect(pressed).toHaveBeenCalledTimes(1);
});

it("takes a press after the person's own wheel also when the chat had just moved the card", async () => {
  const yes = await question();
  await later(RESTS_MS);
  scrolled = 100; // the chat
  await later(LOOK_MS);
  yes.dispatchEvent(new Event("wheel", { bubbles: true }));
  scrolled = 200;
  await later(LOOK_MS);
  expect(yes).not.toHaveAttribute(RESTS);
  click(yes);
  expect(pressed).toHaveBeenCalledTimes(1);
});

it("takes a key or a screen reader at once", async () => {
  click(await question(), 0);
  expect(pressed).toHaveBeenCalledTimes(1);
});

it("takes a press after the person's own scroll, but not after one of the chat", async () => {
  const yes = await question();
  await later(RESTS_MS);
  yes.dispatchEvent(new Event("touchmove", { bubbles: true }));
  scrolled = 200;
  await later(LOOK_MS);
  click(yes);
  expect(pressed).toHaveBeenCalledTimes(1);
  await later(2000);
  scrolled = 400;
  click(yes);
  expect(pressed).toHaveBeenCalledTimes(1);
});

it("leaves every other button alone, and rests while there is no question", async () => {
  const other = document.createElement("button");
  other.addEventListener("click", pressed);
  document.body.append(other);
  await later(0);
  click(other);
  expect(pressed).toHaveBeenCalledTimes(1);
  expect(vi.getTimerCount()).toBe(0);
  const yes = await question();
  expect(vi.getTimerCount()).toBe(1);
  yes.closest("section")?.remove();
  await later(LOOK_MS);
  expect(vi.getTimerCount()).toBe(0);
});
