import { expect, it, vi } from "vitest";
import { stubMediaMatches } from "./mediaQuery";

it("overrides only matching queries and keeps the browser's change listeners", () => {
  stubMediaMatches((query) => query === "(display-mode: standalone)");
  const display = window.matchMedia("(display-mode: standalone)");
  expect(display.matches).toBe(true);
  expect(window.matchMedia("(prefers-color-scheme: dark)").matches).toBe(false);

  const changed = vi.fn();
  display.addEventListener("change", changed);
  display.dispatchEvent(new Event("change"));
  display.removeEventListener("change", changed);
  display.dispatchEvent(new Event("change"));
  expect(changed).toHaveBeenCalledTimes(1);
});
