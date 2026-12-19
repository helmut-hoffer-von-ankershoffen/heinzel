import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { STILL_OPENING_MS, ViewPlaceholder } from "./ViewPlaceholder";

const original = window.matchMedia;
afterEach(() => {
  window.matchMedia = original;
  vi.useRealTimers();
});

describe("ViewPlaceholder", () => {
  beforeEach(() => vi.useFakeTimers());

  it("opens with a padded status naming the view and a progress bar", () => {
    render(<ViewPlaceholder title="Mail" onRetry={() => undefined} />);
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("Opening Mail…");
    expect(status.className).toContain("p-4");
    expect(screen.getByTestId("view-progress").className).toContain("hz-view-progress");
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("names the page when no title is given", () => {
    render(<ViewPlaceholder />);
    expect(screen.getByRole("status")).toHaveTextContent("Opening installed views…");
  });

  it("says it is still opening after a while and retries", () => {
    const retry = vi.fn();
    render(<ViewPlaceholder title="Mail" onRetry={retry} />);
    act(() => void vi.advanceTimersByTime(STILL_OPENING_MS - 1));
    expect(screen.queryByText(/Still opening/)).toBeNull();
    act(() => void vi.advanceTimersByTime(1));
    expect(screen.getByText(/Still opening/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledOnce();
  });

  it("shows a friendly card with Retry on failure", () => {
    const retry = vi.fn();
    render(<ViewPlaceholder failed message="Use the CLI." onRetry={retry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("This view could not open");
    expect(screen.getByText("Use the CLI.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledOnce();
  });

  it("holds a static bar under reduced motion", () => {
    window.matchMedia = ((query: string) => ({
      matches: query.includes("reduce"),
      media: query,
      addEventListener() {},
      removeEventListener() {},
    })) as unknown as typeof window.matchMedia;
    render(<ViewPlaceholder title="Mail" />);
    expect(screen.getByRole("status")).toHaveAttribute("data-motion", "still");
    expect(screen.getByTestId("view-progress").className).not.toContain("hz-view-progress");
  });
});
