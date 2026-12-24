// A start draws in the theme this browser showed last, and changes only what hz answers differently.
import { act, render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { Providers, queryClient } from "@/app/providers";
import { splash } from "@/splash/store";
import { acmeTheme, shell, theme, themeList } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { KEPT_THEME_KEY, keepTheme, readKeptTheme } from "./keptTheme";
import { ThemeTokens } from "./ThemeTokens";

const html = document.documentElement;
const primary = () => html.style.getPropertyValue("--color-primary");
const kept = { theme: { ...acmeTheme, selected: true }, signals: {} };

function Boom(): never {
  throw new Error("kaputt");
}

beforeEach(() => sessionStorage.setItem("hz.token", "test-token"));
afterEach(() => {
  localStorage.clear();
  html.className = "";
  html.removeAttribute("style");
});

/** The app's theme, with an answer of hz that comes when the test lets it. */
function start(list: unknown, signals?: unknown) {
  let resolve = () => {};
  const promise = new Promise<void>((done) => {
    resolve = done;
  });
  mockApi({
    "/api/system/theme/list": () => promise.then(() => list),
    "/api/system/theme/signals": () => promise.then(() => signals ?? { status: 404, body: {} }),
  });
  const client = queryClient();
  const view = render(
    <Providers client={client}>
      <ThemeTokens />
    </Providers>,
  );
  const answer = async () => {
    await act(async () => resolve());
    await waitFor(() => expect(client.getQueryState(keys.system.theme.list)?.status).not.toBe("pending"));
  };
  return { ...view, client, answer };
}

describe("the theme kept for the next start", () => {
  it("is on the page before hz has answered, and lets the splash go", async () => {
    keepTheme(kept);
    const { unmount } = start(themeList("acme"));
    expect(primary()).toBe(acmeTheme.light.primary);
    expect(splash.get().themed).toBe(true);
    unmount();
  });

  it("is waited for on a first start, as nobody knows it yet", async () => {
    const { answer, unmount } = start(themeList("acme"));
    expect(splash.get().themed).toBe(false);
    expect(primary()).toBe("");
    await answer();
    await waitFor(() => expect(splash.get().themed).toBe(true));
    expect(primary()).toBe(acmeTheme.light.primary);
    expect(html).not.toHaveClass("theme-shift"); // the splash was over it
    expect(readKeptTheme()?.theme.name).toBe("acme");
    unmount();
  });

  it("is touched by nothing when hz names the same one", async () => {
    keepTheme(kept);
    const { answer, unmount } = start(themeList("acme"));
    const removed = vi.spyOn(html.style, "removeProperty");
    await answer();
    expect(removed).not.toHaveBeenCalled();
    expect(html).not.toHaveClass("theme-shift");
    unmount();
  });

  it.each([
    ["another theme", themeList("default"), ""],
    [
      "other colours of the same theme",
      themeList("acme", [theme(), { ...acmeTheme, light: { ...acmeTheme.light, primary: "#123456" } }]),
      "#123456",
    ],
  ])("fades over to %s, and keeps that for the next time", async (_name, list, expected) => {
    keepTheme(kept);
    const { answer, unmount } = start(list);
    await answer();
    await waitFor(() => expect(html).toHaveClass("theme-shift"));
    expect(primary()).toBe(expected);
    expect(readKeptTheme()?.theme.name).toBe(list.selected);
    expect(readKeptTheme()?.theme.light.primary).toBe(expected || theme().light.primary);
    unmount();
  });

  it("switches at once when the person picks another one later", async () => {
    keepTheme(kept);
    const { answer, client, unmount } = start(themeList("acme"));
    await answer();
    act(() => client.setQueryData(keys.system.theme.list, themeList("default")));
    await waitFor(() => expect(primary()).toBe(""));
    expect(html).not.toHaveClass("theme-shift");
    unmount();
  });

  it("keeps the time of day too, so the variant shown last does not jump", async () => {
    const evening = {
      ...acmeTheme,
      variant: [{ when: { daypart: ["evening"] }, light: { primary: "#111111" }, dark: {} }],
    } as unknown as typeof acmeTheme;
    keepTheme({ theme: { ...evening, selected: true }, signals: { daypart: "evening" } });
    const { answer, unmount } = start(themeList("acme", [evening]), { daypart: "morning", refresh: 60 });
    expect(primary()).toBe("#111111");
    await answer();
    await waitFor(() => expect(primary()).toBe(acmeTheme.light.primary));
    expect(html).toHaveClass("theme-shift");
    await waitFor(() => expect(readKeptTheme()?.signals.daypart).toBe("morning"));
    unmount();
  });

  it.each([
    ["nothing", "null"],
    ["half a file", '{"theme":{"name":"ac'],
    ["another build's shape", JSON.stringify({ theme: { name: "acme", light: {}, dark: {} }, signals: {} })],
    ["variants it cannot read", JSON.stringify({ theme: { ...acmeTheme, variant: [{}] }, signals: {} })],
    ["an empty font", JSON.stringify({ theme: { ...acmeTheme, fonts: [null] }, signals: {} })],
    [
      "a backdrop without stops",
      JSON.stringify({
        theme: { ...acmeTheme, dark: { ...acmeTheme.dark, backdrop: { gradient: "linear" } } },
        signals: {},
      }),
    ],
  ])("is not drawn from %s, and that goes", async (_name, stored) => {
    localStorage.setItem(KEPT_THEME_KEY, stored);
    const { answer, unmount } = start(themeList("acme"));
    expect(localStorage.getItem(KEPT_THEME_KEY)).toBeNull();
    expect(splash.get().themed).toBe(false); // as on a first visit
    await answer();
    await waitFor(() => expect(primary()).toBe(acmeTheme.light.primary));
    unmount();
  });

  describe("when the whole page breaks", () => {
    // Something no check foresaw: jsdom has no FontFace, so a theme with a font of its own breaks here.
    const broken = JSON.stringify({
      theme: { ...acmeTheme, selected: true, fonts: [{ family: "Acme", url: "/theme-fonts/acme/0.woff2" }] },
      signals: {},
    });
    beforeEach(() => {
      vi.resetModules(); // a page that has just been opened
      vi.spyOn(console, "error").mockImplementation(() => {});
      localStorage.setItem(KEPT_THEME_KEY, broken);
    });

    it("goes for good, and the page starts once more without it", async () => {
      const page = await import("./keptTheme");
      const reload = vi.fn();
      page.startWithoutKeptTheme(reload);
      expect(reload).toHaveBeenCalledOnce();
      expect(localStorage.getItem(KEPT_THEME_KEY)).toBeNull();
      vi.resetModules();
      (await import("./keptTheme")).startWithoutKeptTheme(reload);
      expect(reload).toHaveBeenCalledOnce(); // never in a circle
    });

    it("starts nothing again while the kept theme cannot be deleted: it would never end", async () => {
      const page = await import("./keptTheme");
      const stuck = vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {
        throw new DOMException("blocked", "SecurityError");
      });
      const reload = vi.fn();
      page.startWithoutKeptTheme(reload);
      stuck.mockRestore();
      expect(reload).not.toHaveBeenCalled();
    });

    it("stays when hz had named the theme by then: the fault is another one", async () => {
      const page = await import("./keptTheme");
      page.keepTheme(kept);
      const reload = vi.fn();
      page.startWithoutKeptTheme(reload);
      expect(reload).not.toHaveBeenCalled();
      expect(page.readKeptTheme()?.theme.name).toBe("acme");
    });

    it.each([
      ["a screen", "/"],
      ["a route without a page", "/nowhere"],
    ])("is what the error screen of %s sees to", async (_name, path) => {
      window.history.replaceState({}, "", path);
      mockApi(shell);
      const { App: Page } = await import("@/App");
      render(<Page hasToken />);
      await waitFor(() => expect(localStorage.getItem(KEPT_THEME_KEY)).toBeNull());
      window.history.replaceState({}, "", "/");
    });

    it("is what the outer boundary sees to as well", async () => {
      const { ErrorBoundary } = await import("@/components/ErrorScreen");
      const { Providers: Outer, queryClient: fresh } = await import("@/app/providers");
      mockApi(shell);
      render(
        <Outer client={fresh()}>
          <ErrorBoundary>
            <Boom />
          </ErrorBoundary>
        </Outer>,
      );
      expect(localStorage.getItem(KEPT_THEME_KEY)).toBeNull();
    });
  });

  it("is a convenience: storage that is off changes nothing else", () => {
    const own = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    expect(() => keepTheme(kept)).not.toThrow();
    own.mockRestore();
    keepTheme(kept);
    keepTheme(undefined);
    expect(readKeptTheme()).toBeNull();
  });
});
