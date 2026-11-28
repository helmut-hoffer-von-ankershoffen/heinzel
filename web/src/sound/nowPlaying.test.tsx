import { QueryClientProvider } from "@tanstack/react-query";
import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SchemaSoundscapeView } from "@/api/client";
import { queryClient } from "@/app/providers";
import { fakeMedia } from "@/test/fakeMedia";
import { COMMAND_EVENT, listenNowPlaying, showNowPlaying } from "./nowPlaying";
import { StreamPlayer } from "./StreamPlayer";
import { play, resetSound, soundState } from "./store";

const ORIGIN = "https://www.youtube-nocookie.com";
const stream = {
  provider: "youtube",
  video: "tRsQsTMvPNg",
  embed_url: `${ORIGIN}/embed/tRsQsTMvPNg`,
  frame_origin: ORIGIN,
  watch_url: "https://www.youtube.com/watch?v=tRsQsTMvPNg",
};
const soundscape: SchemaSoundscapeView = {
  name: "fm",
  title: "Example Stream",
  kind: "stream",
  module: "system.sound",
  plugin: "heinzel",
  selected: true,
  effective: true,
  fade_seconds: 0,
  stream,
};

function mount(playing: boolean) {
  const client = queryClient();
  const level = { gain: 0.5, seconds: 0, playing };
  return render(
    <QueryClientProvider client={client}>
      <StreamPlayer soundscape={soundscape} stream={stream} level={level} />
    </QueryClientProvider>,
  );
}

let media: ReturnType<typeof fakeMedia>;
beforeEach(() => {
  media = fakeMedia();
});
afterEach(() => {
  media.restore();
  vi.unstubAllGlobals();
  resetSound();
});

describe("browser Media Session", () => {
  it("describes the player, follows play and pause, and clears on unmount", () => {
    const view = mount(true);
    expect(media.session.metadata).toMatchObject({ title: "Example Stream", artist: "YouTube" });
    expect(media.session.playbackState).toBe("playing");
    view.rerender(
      <QueryClientProvider client={queryClient()}>
        <StreamPlayer soundscape={soundscape} stream={stream} level={{ gain: 0, seconds: 0, playing: false }} />
      </QueryClientProvider>,
    );
    expect(media.session.playbackState).toBe("paused");
    view.unmount();
    expect(media.session.metadata).toBeNull();
    expect(media.session.playbackState).toBe("none");
    expect(media.handlers.size).toBe(0);
  });

  it("routes the system's play, pause and stop to the sound", () => {
    const stop = listenNowPlaying(() => ({
      play: () => play("fm"),
      pause: () => undefined,
      stop: () => undefined,
    }));
    act(() => media.press("play"));
    expect(soundState().playing).toBe(true);
    stop();
    expect(media.handlers.size).toBe(0);
  });
});

describe("iOS app bridge", () => {
  it("reports the YouTube player to the app and never uses the page's Media Session there", () => {
    const nowPlaying = vi.fn().mockResolvedValue(true);
    vi.stubGlobal("heinzelDesktop", { nowPlaying });
    const view = mount(true);
    expect(nowPlaying).toHaveBeenLastCalledWith({ title: "Example Stream", artist: "YouTube", playing: true });
    expect(media.session.metadata).toBeNull();
    view.rerender(
      <QueryClientProvider client={queryClient()}>
        <StreamPlayer soundscape={soundscape} stream={stream} level={{ gain: 0, seconds: 0, playing: false }} />
      </QueryClientProvider>,
    );
    expect(nowPlaying).toHaveBeenLastCalledWith({ title: "Example Stream", artist: "YouTube", playing: false });
    // Play and pause update the one entry; only the player's end clears it.
    expect(nowPlaying).not.toHaveBeenCalledWith(null);
    view.unmount();
    expect(nowPlaying).toHaveBeenLastCalledWith(null);
  });

  it("follows the app's system commands", () => {
    vi.stubGlobal("heinzelDesktop", { nowPlaying: vi.fn().mockResolvedValue(true) });
    const calls: string[] = [];
    const stop = listenNowPlaying(() => ({
      play: () => calls.push("play"),
      pause: () => calls.push("pause"),
      stop: () => calls.push("stop"),
    }));
    for (const action of ["pause", "play", "stop", "next"])
      window.dispatchEvent(new CustomEvent(COMMAND_EVENT, { detail: { action } }));
    expect(calls).toEqual(["pause", "play", "stop"]);
    stop();
    window.dispatchEvent(new CustomEvent(COMMAND_EVENT, { detail: { action: "play" } }));
    expect(calls).toEqual(["pause", "play", "stop"]);
  });

  it("survives an app that refuses the report", async () => {
    vi.stubGlobal("heinzelDesktop", { nowPlaying: vi.fn().mockRejectedValue(new Error("closed")) });
    expect(() => showNowPlaying({ title: "Example Stream", artist: "YouTube", playing: true })).not.toThrow();
    await Promise.resolve();
  });
});
