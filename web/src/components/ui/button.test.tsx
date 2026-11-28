import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { Button } from "./button";

it("is outlined by default: rust is a state, never an action's fill", () => {
  render(<Button>Save</Button>);
  const button = screen.getByRole("button", { name: "Save" });
  expect(button).toHaveClass("border", "bg-card");
  expect(button).not.toHaveClass("bg-primary");
});

it("draws the one filled action, a dialog's commit, in solid ink", () => {
  render(<Button variant="solid">Install</Button>);
  expect(screen.getByRole("button", { name: "Install" })).toHaveClass("bg-foreground", "text-background");
});

it('keeps variant="default" for ABI 1 plugin views: outlined, with a development warning, never a throw', () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  render(<Button variant="default">Send</Button>);
  const button = screen.getByRole("button", { name: "Send" });
  expect(button).toHaveClass("border", "bg-card");
  expect(button).not.toHaveClass("bg-primary");
  expect(warn).toHaveBeenCalledWith(expect.stringMatching(/variant="default"/));
  warn.mockRestore();
});
