// The floating player and a phone's bar at the bottom, which holds "Open navigation": the bar moves while the card
// stands there (the visualiser's stage opens below it once sound plays), and the card makes way for as long as it does.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { registerSlot, resetDock, setFloating, setPhoneDocked } from "./dock";
import { PlayerCard } from "./PlayerCard";

const WINDOW = { width: 390, height: 844 };
/** The bar's upper edge with nothing below it, and with the stage (80 px) open. */
const [LOW, HIGH] = [799, 719];

const observers = new Set<{ seen: Set<Element>; call: () => void }>();
class Sizes {
  seen = new Set<Element>();
  call: () => void;
  constructor(call: () => void) {
    this.call = call;
    observers.add(this);
  }
  observe(element: Element) {
    this.seen.add(element);
  }
  unobserve(element: Element) {
    this.seen.delete(element);
  }
  disconnect() {
    observers.delete(this);
  }
}

let edge = LOW;
const bar = document.createElement("nav");
bar.dataset.phoneNavigation = "";
bar.getBoundingClientRect = () => new DOMRect(0, edge, 268, 44);
const room = document.createElement("div");
room.className = "workspace-scroll";
const slot = document.createElement("div");
slot.hidden = true; // the phone shell's

/** The bar goes to `to`: it keeps its own size, the room above it does not. */
const move = (to: number) =>
  act(() => {
    edge = to;
    for (const { seen, call } of [...observers]) if (seen.has(room)) call();
  });

function show(height: number, artwork = false) {
  render(
    <PlayerCard title="Larch FM" host="larch.example" artwork={artwork ? <i /> : undefined}>
      <button type="button">Pause</button>
    </PlayerCard>,
  );
  const card = screen.getByRole("region", { name: "Larch FM player" });
  card.getBoundingClientRect = () => {
    const top = card.style.top ? Number.parseFloat(card.style.top) : 0;
    return new DOMRect(0, top, 366, height);
  };
  Object.defineProperty(card, "scrollHeight", { value: height });
  const stage = card.querySelector("[data-player-stage]");
  if (stage) stage.getBoundingClientRect = () => new DOMRect(0, 0, 350, 197);
  act(() => {
    for (const { seen, call } of [...observers]) if (seen.has(card)) call();
  });
  return card;
}
const bottom = (card: HTMLElement) => WINDOW.height - Number.parseFloat(card.style.bottom);

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", Sizes);
  vi.stubGlobal("innerWidth", WINDOW.width);
  vi.stubGlobal("innerHeight", WINDOW.height);
  document.body.append(room, bar);
  edge = LOW;
  resetDock();
  registerSlot(slot);
  setPhoneDocked(false);
});
afterEach(() => {
  registerSlot(null);
  resetDock();
  room.remove();
  bar.remove();
  observers.clear();
});

describe("the floating player on a phone", () => {
  it.each([
    ["with art", true],
    ["without art, as a playlist's", false],
  ])("goes up with the bar at the bottom, and down again (%s)", (_, artwork) => {
    const card = show(420, artwork);
    const first = bottom(card);
    expect(first).toBeLessThanOrEqual(LOW);
    move(HIGH);
    expect(bottom(card)).toBeLessThanOrEqual(HIGH);
    move(LOW);
    expect(bottom(card)).toBe(first);
  });

  it("ends above a bar that comes after the card, also when the card is as high as the window", () => {
    bar.remove();
    const card = show(900, true);
    document.body.append(bar);
    move(LOW);
    expect(bottom(card)).toBeLessThanOrEqual(LOW);
  });

  it("makes way where a person put it, and goes back to that place", () => {
    setFloating(12, 370);
    const card = show(420);
    const saved = localStorage.getItem("hz.sound.player");
    expect(card.style.top).toBe("370px");
    move(HIGH);
    expect(card.style.top).toBe(`${HIGH - 420}px`);
    expect(localStorage.getItem("hz.sound.player")).toBe(saved);
    move(LOW);
    expect(card.style.top).toBe("370px");
  });

  it("moves with the arrow keys from where it stands", () => {
    setFloating(12, 370);
    const card = show(420);
    move(HIGH);
    fireEvent.keyDown(screen.getByRole("button", { name: "Move the player (arrow keys)" }), { key: "ArrowUp" });
    expect(card.style.top).toBe(`${HIGH - 420 - 16}px`);
  });
});
