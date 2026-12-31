import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { askFor, partAsked } from "./parts";
import { useLed } from "./useLed";

function Customize() {
  const who = useLed("who");
  return (
    <section data-inside-view="">
      <h2 ref={who} tabIndex={-1}>
        Helmi
      </h2>
      <textarea aria-label="Task" />
    </section>
  );
}

afterEach(() => {
  act(() => askFor(null));
  vi.useRealTimers();
});

it("leaves the cursor in a task entered before the heading's frame", () => {
  vi.useFakeTimers();
  askFor("who");
  render(<Customize />);
  const task = screen.getByRole("textbox");
  task.focus();
  act(() => vi.advanceTimersToNextFrame());
  expect(task).toHaveFocus();
  expect(partAsked()).toBeNull();
});

it("still leads to the heading when nobody has entered the field", () => {
  vi.useFakeTimers();
  askFor("who");
  render(<Customize />);
  act(() => vi.advanceTimersToNextFrame());
  expect(screen.getByRole("heading")).toHaveFocus();
  expect(partAsked()).toBeNull();
});
