import { afterEach, describe, expect, it, vi } from "vitest";
import { onMenuAction } from "@/about/menu";
import { openLink } from "./openLink";

type Desktop = { heinzelDesktop?: unknown };
const host = window as Window & Desktop;

afterEach(() => {
  delete host.heinzelDesktop;
  vi.restoreAllMocks();
});

describe("openLink (syexk)", () => {
  it("asks the host's built-in browser for a new tab first and shows its panel", async () => {
    const browser = vi.fn(async () => ({ ok: true }));
    host.heinzelDesktop = { browser };
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const shown = vi.fn();
    const stop = onMenuAction(["browser-show"], () => shown());
    try {
      expect(await openLink("https://example.test/a")).toBe("app");
    } finally {
      stop();
    }
    expect(browser).toHaveBeenCalledWith({ action: "new-tab", url: "https://example.test/a" });
    expect(shown).toHaveBeenCalledTimes(1);
    expect(open).not.toHaveBeenCalled();
  });

  it("still shows the panel when the host refuses the tab (every tab in use), never a second window", async () => {
    host.heinzelDesktop = { browser: vi.fn(async () => Promise.reject(new Error("all tabs in use"))) };
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const shown = vi.fn();
    const stop = onMenuAction(["browser-show"], () => shown());
    try {
      expect(await openLink("https://example.test/b")).toBe("app");
    } finally {
      stop();
    }
    expect(shown).toHaveBeenCalledTimes(1);
    expect(open).not.toHaveBeenCalled();
  });

  it("sends a Zoom join link to the system, not into a built-in browser tab (pp0x)", async () => {
    const browser = vi.fn(async () => ({ ok: true }));
    host.heinzelDesktop = { browser };
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const shown = vi.fn();
    const stop = onMenuAction(["browser-show"], () => shown());
    try {
      expect(await openLink("https://us02web.zoom.us/j/123456789?pwd=abc")).toBe("window");
      expect(await openLink("https://meet.google.com/abc-defg-hij")).toBe("window");
    } finally {
      stop();
    }
    expect(open).toHaveBeenCalledWith("https://us02web.zoom.us/j/123456789?pwd=abc", "_blank", "noopener,noreferrer");
    expect(browser).not.toHaveBeenCalled();
    expect(shown).not.toHaveBeenCalled();
  });

  it("opens a plain-http bookmark in the system, never as an empty built-in New tab (279a7)", async () => {
    const browser = vi.fn(async () => ({ ok: true }));
    host.heinzelDesktop = { browser };
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    expect(await openLink("http://example.test/bookmark")).toBe("window");
    expect(open).toHaveBeenCalledWith("http://example.test/bookmark", "_blank", "noopener,noreferrer");
    expect(browser).not.toHaveBeenCalled();
  });

  it("opens a new browser tab when no host adapter is there", async () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    expect(await openLink("http://example.test/c")).toBe("window");
    expect(open).toHaveBeenCalledWith("http://example.test/c", "_blank", "noopener,noreferrer");
  });

  it("accepts only http and https links", async () => {
    const browser = vi.fn();
    host.heinzelDesktop = { browser };
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    for (const url of ["javascript:alert(1)", "file:///etc/passwd", "heinzel://open", "not a url"])
      expect(await openLink(url)).toBe("refused");
    expect(browser).not.toHaveBeenCalled();
    expect(open).not.toHaveBeenCalled();
  });
});
