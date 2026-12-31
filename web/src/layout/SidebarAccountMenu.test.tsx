import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

afterEach(() => vi.restoreAllMocks());

it("keeps the rail account menu on screen when suggestions arrive after it opens", async () => {
  vi.stubGlobal("innerWidth", 844);
  vi.stubGlobal(
    "visualViewport",
    Object.assign(new EventTarget(), { width: 844, height: 390, offsetLeft: 0, offsetTop: 0 }),
  );
  // The jsdom ResizeObserver is inert: a browser can see the new rows before its first resize delivery.
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    if (this.getAttribute("aria-label") === "Mira Example") return new DOMRect(0, 335.5, 43.5, 44);
    if (this.getAttribute("role") === "menu") {
      const height = this.querySelector("[aria-keyshortcuts]") ? 374 : 330;
      return new DOMRect(0, Number.parseFloat(this.style.top) || 0, 256, height);
    }
    return new DOMRect();
  });
  let releaseSuggestions!: () => void;
  const ready = new Promise((resolve) => {
    releaseSuggestions = () => resolve({ ready: true });
  });
  mockApi({ ...shell, "/api/suggest/ready": () => ready });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Mira Example" }));
  const menu = screen.getByRole("menu");
  expect(menu).toHaveStyle({ top: "49.5px" });

  releaseSuggestions();
  await screen.findByRole("menuitem", { name: /Suggest a change/ });

  expect(menu.getBoundingClientRect().bottom).toBeLessThanOrEqual(390);
});
