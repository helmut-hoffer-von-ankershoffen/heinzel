import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { CopyCommand } from "@/components/common";

it("keeps a long command readable: it wraps and its buttons move below instead of cutting it", () => {
  const command = "hz heinzel new my-first-heinzel";
  render(<CopyCommand command={command} />);
  const code = screen.getByText(command);
  expect(code).not.toHaveClass("truncate");
  expect(code).toHaveClass("wrap-anywhere");
  expect(code.parentElement).toHaveClass("flex-wrap");
  const copy = screen.getByRole("button", { name: `Copy the command ${command}` });
  const run = screen.getByRole("button", { name: `Run in terminal: ${command}` });
  expect(copy.parentElement).toBe(run.parentElement);
  expect(copy.parentElement).toHaveClass("shrink-0");
});
