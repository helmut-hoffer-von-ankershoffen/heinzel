// The page's first step (main.tsx): what leaves before the app is drawn, and what it does when nothing could be drawn.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { KEPT_THEME_KEY } from "@/layout/keptTheme";
import { acmeTheme } from "@/test/fixtures";

beforeEach(() => vi.resetModules()); // each test opens the page anew
afterEach(() => {
  vi.doUnmock("@/App");
  document.body.innerHTML = "";
});

it("asks hz before it draws the app, whose screens ask some 25 questions at once", async () => {
  document.body.innerHTML = '<div id="root"></div>';
  localStorage.setItem("hz.device", "test-device");
  const root = document.getElementById("root") as HTMLElement;
  const asked: { path: string; drawn: boolean }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((request: Request | string | URL) => {
      const { pathname } = new URL(request instanceof Request ? request.url : request, window.location.href);
      asked.push({ path: pathname, drawn: root.childElementCount > 0 });
      return new Promise(() => {});
    }),
  );
  await import("./main");
  // Of the rest only a few go at a time (`readTurns.ts`), so none of them holds these two up.
  await vi.waitFor(() => expect(asked.some(({ drawn }) => drawn)).toBe(true));
  // In this order: the start picture waits for the first, the first screen's card for the second.
  expect(asked.filter(({ drawn }) => !drawn).map(({ path }) => path)).toEqual(["/api/lifecycle", "/api/org/meetings"]);
});

it("drops the kept theme when not even an error screen could be drawn", async () => {
  document.body.innerHTML = '<div id="root"></div>';
  localStorage.setItem("hz.device", "test-device");
  localStorage.setItem(KEPT_THEME_KEY, JSON.stringify({ theme: acmeTheme, signals: {} }));
  const reported = vi.fn();
  vi.stubGlobal("reportError", reported);
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise(() => {})),
  );
  vi.spyOn(console, "error").mockImplementation(() => {}); // jsdom can't load a page again, and says so
  const fault = new Error("the start picture broke");
  vi.doMock("@/App", () => ({
    askFirstScreen: () => {},
    App: () => {
      throw fault;
    },
  }));
  await import("./main");
  await vi.waitFor(() => expect(localStorage.getItem(KEPT_THEME_KEY)).toBeNull());
  expect(reported).toHaveBeenCalledWith(fault);
});
