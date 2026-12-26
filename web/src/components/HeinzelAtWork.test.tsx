import { act, cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { HeinzelAtWork, LIVELY_MS, MOVES_MS, PICTURES, RESTS_MS } from "./HeinzelAtWork";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const figure = () => document.querySelector("[data-picture]") as HTMLElement;

describe("the Heinzel at work", () => {
  it.each(PICTURES)("shows itself and what it holds: %s", (does) => {
    render(<HeinzelAtWork look={{ hat: "teal" }} does={does} since={Date.now()} />);
    expect(figure()).toHaveAttribute("aria-hidden", "true");
    expect(figure().querySelectorAll(".hz-at-work-self svg")).toHaveLength(2);
    // Each picture is told apart by more than how it moves, for whoever sees it standing still.
    expect(figure().childElementCount).toBeGreaterThan(1);
  });

  it("keeps the eyes under its sunglasses", () => {
    render(<HeinzelAtWork look={{ accessories: ["sunglasses"] }} does="read" since={Date.now()} />);
    expect(figure().querySelectorAll(".hz-at-work-self svg")).toHaveLength(1);
  });

  it("calms down on long work: it moves for a moment, then rests", () => {
    vi.useFakeTimers();
    render(<HeinzelAtWork look={{}} does="read" since={Date.now()} />);
    act(() => vi.advanceTimersByTime(LIVELY_MS - 1));
    expect(figure()).toHaveAttribute("data-moves");
    act(() => vi.advanceTimersByTime(1));
    expect(figure()).not.toHaveAttribute("data-moves");
    act(() => vi.advanceTimersByTime(RESTS_MS));
    expect(figure()).toHaveAttribute("data-moves");
    act(() => vi.advanceTimersByTime(MOVES_MS));
    expect(figure()).not.toHaveAttribute("data-moves");
  });

  it("is calm soon in a window that opens on work begun long ago", () => {
    vi.useFakeTimers();
    render(<HeinzelAtWork look={{}} does="read" since={Date.now() - 10 * LIVELY_MS} />);
    act(() => vi.advanceTimersByTime(MOVES_MS));
    expect(figure()).not.toHaveAttribute("data-moves");
  });
});
