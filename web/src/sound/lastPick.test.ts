import { afterEach, describe, expect, it, vi } from "vitest";
import { albumAction } from "./album";
import { ALBUMS, FIRST_ALBUM } from "./albums";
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
    expect(pickOf({ ...idle, albumSelected: true }, "rain")).toEqual({ kind: "album", album: FIRST_ALBUM.id });
    expect(pickOf({ ...idle, started: true, playing: true }, "rain")).toEqual({ kind: "soundscape", name: "rain" });
    expect(pickOf({ ...idle, started: true, playing: false }, "rain")).toBeNull();
    expect(pickOf(idle, "rain")).toBeNull();
  });

  it("restores the album in the Mac app with the same calls as its Play", async () => {
    const album = vi.fn(async () => ({ phase: "ready", playing: true }));
    vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS", album });
    rememberLastPick({ ...soundState(), albumSelected: true }, null);
    expect(readLastPick()).toEqual({ kind: "album", album: FIRST_ALBUM.id });
    restoreLastPick(null);
    expect(soundState().albumSelected).toBe(true);
    expect(album).toHaveBeenCalledWith("play");
  });

  const twoAlbums = () => {
    const album = vi.fn(async (_action: string, options?: { albumID?: string }) => ({
      phase: "ready",
      playing: true,
      media: { albumID: options?.albumID ?? null, selectedTrackID: null, tracks: [], extendedVideo: null },
    }));
    const albums = ALBUMS.map(({ id }) => id);
    vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS", album, albums });
    return album;
  };

  it("keeps which album played, and plays that one again", async () => {
    const newest = ALBUMS[0]?.id ?? "";
    twoAlbums();
    await albumAction("play", { albumID: newest });
    rememberLastPick({ ...soundState(), albumSelected: true }, null);
    resetSound();
    const album = twoAlbums();
    expect(readLastPick()).toEqual({ kind: "album", album: newest });
    restoreLastPick(null);
    expect(soundState().albumSelected).toBe(true);
    expect(album).toHaveBeenCalledWith("play", { albumID: newest });
  });

  it("means the first album where the saved state names none, or one that is gone", () => {
    for (const saved of [{ kind: "album" }, { kind: "album", album: "gone" }, { kind: "album", album: 7 }]) {
      localStorage.setItem("hz.sound.last", JSON.stringify(saved));
      expect(readLastPick()).toEqual({ kind: "album", album: FIRST_ALBUM.id });
    }
    const album = twoAlbums();
    restoreLastPick(null);
    expect(album).toHaveBeenCalledWith("play", { albumID: FIRST_ALBUM.id });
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
