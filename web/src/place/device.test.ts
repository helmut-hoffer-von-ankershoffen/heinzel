import { afterEach, describe, expect, it, vi } from "vitest";
import { deviceHeaders, forgetOwnId, noteTouch, ownId, switchedOff } from "./device";

type AppWindow = Window & { heinzelDesktop?: unknown };

afterEach(() => {
  vi.restoreAllMocks();
  delete (window as AppWindow).heinzelDesktop;
  localStorage.clear();
  forgetOwnId();
});

describe("what a request says of its device", () => {
  it("keeps one random id per browser and throws it away on signing out", () => {
    const id = ownId();
    expect(id).toMatch(/^[0-9a-f]{32}$/);
    expect(ownId()).toBe(id);
    switchedOff.set(true);
    forgetOwnId();
    expect(ownId()).not.toBe(id);
    expect(switchedOff.get()).toBe(false);
  });

  it("takes the app's own id, so that the app and its page are one device", () => {
    (window as AppWindow).heinzelDesktop = { clientFlavor: "native", place: { id: "from-the-app-0001" } };
    expect(deviceHeaders()["X-Heinzel-Device"]).toBe("from-the-app-0001");
    // Without it hz would take the app for a browser, whose place no job goes by.
    expect(deviceHeaders()["X-Heinzel-Screen"]).toBe("mac-app");
    expect(localStorage.length).toBe(0);
  });

  it("still has one id for the page where nothing can be kept", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("closed");
    });
    const id = ownId();
    expect(id).toMatch(/^[0-9a-f]{32}$/);
    expect(ownId()).toBe(id);
    expect(switchedOff.get()).toBe(false);
  });

  it("says the zone, and for a minute that somebody is at it", () => {
    noteTouch(1_000_000);
    expect(deviceHeaders(1_030_000)["X-Heinzel-Touched"]).toBe("1");
    expect(deviceHeaders(1_060_000)["X-Heinzel-Touched"]).toBeUndefined();
    expect(deviceHeaders()["X-Heinzel-Screen"]).toBe("browser");
    expect(deviceHeaders()["X-Heinzel-Clock"]).toBe(Intl.DateTimeFormat().resolvedOptions().timeZone);
  });
});
