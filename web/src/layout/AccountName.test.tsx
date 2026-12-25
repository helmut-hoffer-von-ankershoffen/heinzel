import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { expectAccessible } from "@/test/render";
import { AccountName, roleName } from "./AccountName";

// One character is 10 px wide, the arrow and the gaps take 30; jsdom lays nothing out itself.
let room = 0;
let resized = () => {};
const wide = (element: Element) => (element.querySelector("[aria-hidden]") ?? element).textContent.length * 10;

beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
    measureText: (text: string) => ({ width: text.length * 10 }),
  } as unknown as null);
  const line = (element: Element) => element.matches("span.flex");
  vi.spyOn(Element.prototype, "clientWidth", "get").mockImplementation(function (this: Element) {
    return line(this) ? room : wide(this);
  });
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(function (this: Element) {
    return wide(this);
  });
  vi.spyOn(Element.prototype, "scrollWidth", "get").mockImplementation(function (this: Element) {
    return wide(this);
  });
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    const texts = this.matches("svg") ? [...(this.parentElement?.children ?? [])].slice(0, -1) : [];
    return new DOMRect(0, 0, texts.length ? texts.reduce((sum, text) => sum + wide(text), 30) : room, 20);
  });
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(then: () => void) {
        resized = then;
      }
      observe() {}
      disconnect() {}
    },
  );
});
afterEach(() => vi.restoreAllMocks());

const button = () => screen.getByRole("button");

it("writes the role out where it fits, and follows the width of the line", () => {
  room = 290; // "Mira" 40, "· Engineering Manager" 210, 30 for the rest
  render(
    <button type="button">
      <AccountName name="Mira" job="engineering-manager" />
    </button>,
  );
  expect(screen.getByText("· Engineering Manager")).toBeVisible();
  room = 270;
  act(resized);
  expect(screen.queryByText("· Engineering Manager")).toBeNull();
  expect(screen.getByText("· EM")).toBeVisible();
  room = 280;
  act(resized);
  expect(screen.getByText("· Engineering Manager")).toBeVisible();
});

it("says the whole word in the tooltip and to a screen reader where only the short form fits", async () => {
  room = 100;
  const { container } = render(
    <button type="button">
      <AccountName name="Mira" job="engineer" />
    </button>,
  );
  expect(screen.getByText("· IC").parentElement).toHaveAttribute("title", "Engineer");
  expect(button()).toHaveAccessibleName(/^Mira ?Engineer$/);
  await expectAccessible(container);
});

it("shows a role a layer added as it is, and nothing without one", () => {
  room = 100;
  const { rerender } = render(<AccountName name="Mira" job="staff-engineer" />);
  expect(screen.getByText("· staff engineer")).toBeVisible();
  rerender(<AccountName name="Mira" />);
  expect(screen.queryByText(/·/)).toBeNull();
  expect(roleName("program-manager")).toEqual({ word: "Program Manager", short: "TPM" });
});
