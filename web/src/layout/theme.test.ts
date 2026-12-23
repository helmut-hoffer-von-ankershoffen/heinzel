import { afterEach, expect, it, vi } from "vitest";
import { applyTheme, followSystem } from "./theme";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  document.documentElement.className = "";
});

function system() {
  const media = Object.assign(new EventTarget(), { matches: false });
  vi.stubGlobal("matchMedia", () => media);
  const turn = (dark: boolean) => {
    media.matches = dark;
    media.dispatchEvent(new Event("change"));
    return document.documentElement.classList.contains("dark");
  };
  return turn;
}

it("follows the system's dark mode with no theme button on the page", () => {
  const turn = system();
  applyTheme();
  const stop = followSystem();
  expect(turn(true)).toBe(true);
  expect(turn(false)).toBe(false);
  stop();
  expect(turn(true)).toBe(false);
});

it("keeps the mode the person picked", () => {
  const turn = system();
  localStorage.setItem("hz.theme", "light");
  applyTheme();
  const stop = followSystem();
  expect(turn(true)).toBe(false);
  stop();
});
