import { afterEach, describe, expect, it, vi } from "vitest";
import { followTokenLinks, sessionToken } from "./token";

function NoSurface() {
  return null;
}

afterEach(() => {
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("followTokenLinks", () => {
  it("adopts a token that arrives as a fragment change and reloads the page", () => {
    const reload = vi.fn();
    followTokenLinks(window, reload);
    window.history.replaceState(null, "", "/?surface=menubar-calendar&layout=sections#token=fresh-token");
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    expect(sessionToken()).toBe("fresh-token");
    expect(window.location.hash).toBe("");
    expect(window.location.search).toBe("?surface=menubar-calendar&layout=sections");
    expect(reload).toHaveBeenCalledOnce();
  });

  it("ignores a fragment change without a token", () => {
    const reload = vi.fn();
    followTokenLinks(window, reload);
    window.history.replaceState(null, "", "/#other=1");
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    expect(reload).not.toHaveBeenCalled();
  });
});

// The Mac menu bar window keeps its page and loads the same address again with a fresh `#token=…` (after an hour,
// or after a failed try). Only the fragment changes, so the page must reload itself, or it never says "ready" again
// and the window's grey loading stand-ins stay on top of it (the empty Meetings and Calendar boxes).
describe("the menu bar surface boot", () => {
  it("follows token links like the app does", async () => {
    vi.resetModules();
    const follow = vi.fn();
    vi.doMock("@/api/token", async (original) => ({
      ...(await original<typeof import("./token")>()),
      followTokenLinks: follow,
    }));
    vi.doMock("@/layout/MenuBarCalendar", async (original) => ({
      ...(await original<typeof import("@/layout/MenuBarCalendar")>()),
      MenuBarSurface: NoSurface,
    }));
    window.history.replaceState(null, "", "/?surface=menubar-calendar&layout=sections&mode=dark");
    await import("@/main");
    expect(follow).toHaveBeenCalledOnce();
    vi.doUnmock("@/api/token");
    vi.doUnmock("@/layout/MenuBarCalendar");
  });
});
