// Buttons that come back beside Send take no press at first, and the focus finds the plus while they are away.
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { focusBack, JUST_MOVED_MS, NARROW, useJustMoved } from "./stepAside";

const pressed = vi.fn();
let width = NARROW - 1;

function Row({ writes }: { writes: boolean }) {
  const field = useRef<HTMLDivElement>(null);
  const tooEarly = useJustMoved(field, !writes);
  return (
    <div
      ref={(element) => {
        field.current = element;
        if (element) Object.defineProperty(element, "offsetWidth", { configurable: true, value: width });
      }}
      data-chat-field=""
    >
      <button type="button" data-chat-plus="">
        Plus
      </button>
      <div hidden={writes} onClickCapture={tooEarly}>
        <button type="button" onClick={pressed}>
          Sonnet
        </button>
      </div>
    </div>
  );
}
const press = (detail: number) => fireEvent.click(screen.getByRole("button", { name: "Sonnet" }), { detail });

afterEach(() => {
  vi.restoreAllMocks();
  pressed.mockClear();
  width = NARROW - 1;
});

it("lets a finger through at once when nothing has moved", () => {
  render(<Row writes={false} />);
  press(1);
  expect(pressed).toHaveBeenCalledOnce();
});

it("takes no press of a finger just after it came back, but one of a key", () => {
  const now = vi.spyOn(performance, "now").mockReturnValue(1000);
  const { rerender } = render(<Row writes />);
  rerender(<Row writes={false} />);
  now.mockReturnValue(1000 + JUST_MOVED_MS - 1);
  press(1);
  expect(pressed).not.toHaveBeenCalled();
  press(0);
  expect(pressed).toHaveBeenCalledOnce();
  now.mockReturnValue(1000 + JUST_MOVED_MS);
  press(1);
  expect(pressed).toHaveBeenCalledTimes(2);
});

it("holds nothing back in a wide field, where nothing moves", () => {
  width = NARROW;
  vi.spyOn(performance, "now").mockReturnValue(1000);
  const { rerender } = render(<Row writes />);
  rerender(<Row writes={false} />);
  press(1);
  expect(pressed).toHaveBeenCalledOnce();
});

it("gives the focus to the plus while the button is away", async () => {
  render(<Row writes={false} />);
  const button = screen.getByRole("button", { name: "Sonnet" });
  await userEvent.setup().tab();
  act(() => focusBack(button));
  expect(button).toHaveFocus();
  // A browser focuses nothing that is not shown; jsdom would.
  act(() => button.blur());
  vi.spyOn(button, "focus").mockImplementation(() => {});
  act(() => focusBack(button));
  expect(screen.getByRole("button", { name: "Plus" })).toHaveFocus();
});
