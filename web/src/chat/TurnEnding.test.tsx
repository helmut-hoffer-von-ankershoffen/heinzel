import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it, vi } from "vitest";
import { TurnEnding } from "./TurnEnding";

it("says that the person's own limit ended it, and leads to that one setting", () => {
  render(<TurnEnding ending="tokens" limit="heinzel.message_max_usd" onGoOn={vi.fn()} />, { wrapper: MemoryRouter });
  expect(screen.getByText("Ended at your limit")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Go on" })).toBeEnabled();
  expect(screen.getByText("Change the limit")).toBeVisible(); // words, not only an icon
  expect(screen.getByRole("link", { name: "Change the limit" })).toHaveAttribute(
    "href",
    "/?settings=&q=heinzel.message_max_usd",
  );
});

it("offers no limit to change where none was reached", () => {
  render(<TurnEnding ending="tokens" />, { wrapper: MemoryRouter });
  expect(screen.getByText("Ended at the most one answer may use")).toBeInTheDocument();
  expect(screen.queryByRole("link")).toBeNull();
});
