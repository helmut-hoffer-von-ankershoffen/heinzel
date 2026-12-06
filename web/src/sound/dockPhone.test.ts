import { beforeEach, describe, expect, it, vi } from "vitest";

const KEY = "hz.sound.player";

async function loadDock() {
  vi.resetModules();
  return import("./dock");
}

describe("the phone drawer dock", () => {
  beforeEach(() => localStorage.removeItem(KEY));

  it("starts attached for a viewer who never chose", async () => {
    const dock = await loadDock();
    expect(dock.drawerHostsPlayer).toBeTypeOf("function");
    localStorage.setItem(KEY, JSON.stringify({ docked: true, phone: false, x: null, y: null, width: null }));
    const saved = await loadDock(); // saved by an earlier build that wrote the default as if chosen
    saved.mountCard();
    expect(saved.drawerHostsPlayer()).toBe(true);
  });

  it("starts attached with nothing stored", async () => {
    const dock = await loadDock();
    dock.mountCard();
    expect(dock.drawerHostsPlayer()).toBe(true);
  });

  it("keeps a player the viewer detached floating after a reload", async () => {
    const first = await loadDock();
    first.setPhoneDocked(false);
    expect(JSON.parse(localStorage.getItem(KEY) ?? "{}")).toMatchObject({ phone: false, phoneChosen: true });
    const reloaded = await loadDock();
    reloaded.mountCard();
    expect(reloaded.drawerHostsPlayer()).toBe(false);
  });

  it("keeps an attach the viewer chose", async () => {
    const first = await loadDock();
    first.setPhoneDocked(true);
    const reloaded = await loadDock();
    reloaded.mountCard();
    expect(reloaded.drawerHostsPlayer()).toBe(true);
  });
});
