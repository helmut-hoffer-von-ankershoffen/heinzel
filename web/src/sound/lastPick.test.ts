import { afterEach, describe, expect, it, vi } from "vitest";
import { pickOf, readLastPick, rememberLastPick, restoreLastPick } from "./lastPick";
import { resetSound, soundState } from "./store";

const mac = () => vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS", album: vi.fn() });

afterEach(() => {
  resetSound();
  vi.unstubAllGlobals();
});

describe("the last pick (5325r)", () => {
  it("is the album while it is chosen, a soundscape while it plays, and nothing once paused", () => {
    const idle = soundState();
    expect(pickOf({ ...idle, albumSelected: true }, "rain")).toEqual({ kind: "album" });
    expect(pickOf({ ...idle, started: true, playing: true }, "rain")).toEqual({ kind: "soundscape", name: "rain" });
    expect(pickOf({ ...idle, started: true, playing: false }, "rain")).toBeNull();
    expect(pickOf(idle, "rain")).toBeNull();
  });

  it("restores the album in the Mac app with the same calls as its Play", async () => {
    const album = vi.fn(async () => ({ phase: "ready", playing: true }));
    vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS", album });
    rememberLastPick({ ...soundState(), albumSelected: true }, null);
    expect(readLastPick()).toEqual({ kind: "album" });
    restoreLastPick(null);
    expect(soundState().albumSelected).toBe(true);
    expect(album).toHaveBeenCalledWith("play");
  });

  it("does not override a soundscape picked elsewhere since", () => {
    mac();
    rememberLastPick({ ...soundState(), started: true, playing: true }, "rain");
    restoreLastPick("fixture-radio");
    expect(soundState().playing).toBe(false);
    restoreLastPick("rain");
    expect(soundState()).toMatchObject({ playing: true, soundscape: "rain" });
  });

  it("keeps nothing outside the Mac app", () => {
    vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "iOS" });
    rememberLastPick({ ...soundState(), started: true, playing: true }, "rain");
    expect(localStorage.getItem("hz.sound.last")).toBeNull();
  });
});
