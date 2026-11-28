import { describe, expect, it } from "vitest";
import type { AlbumSnapshot } from "./album";
import { gridFor } from "./beat";
import { playheadReport } from "./playhead";

const album = (change: Partial<AlbumSnapshot> = {}): AlbumSnapshot => ({
  active: true,
  phase: "ready",
  verified: 1,
  total: 1,
  verifiedBytes: 1,
  totalBytes: 1,
  error: null,
  title: "Berlin Lunch",
  playing: true,
  repeatMode: "Off",
  positionSeconds: 12.5,
  media: { albumID: "a", selectedTrackID: "berlin-lunch", tracks: [], extendedVideo: null },
  ...change,
});
const selected = { albumSelected: true };

describe("playheadReport", () => {
  it("follows the native album's real position with the selected track's measured grid", () => {
    expect(gridFor("berlin-lunch")).toMatchObject({ bpm: expect.any(Number), offsetSeconds: expect.any(Number) });
    expect(playheadReport(album(), selected, true, null)).toEqual({
      playing: true,
      position: 12.5,
      key: "berlin-lunch",
      grid: gridFor("berlin-lunch"),
    });
  });

  it("is still, not gone, while the album is paused; gone once it is off or another source is chosen", () => {
    expect(playheadReport(album({ playing: false }), selected, true, null)).toMatchObject({ playing: false });
    expect(playheadReport(album({ playing: false, active: false }), selected, true, null)).toBeNull();
    expect(playheadReport(album(), { albumSelected: false }, true, null)).toBeNull();
    expect(playheadReport(album(), selected, false, null)).toBeNull();
    expect(playheadReport(null, selected, true, null)).toBeNull();
  });

  it("starts each track at its own position and grid, and a track without a grid bobs", () => {
    const next = playheadReport(
      album({
        positionSeconds: 0,
        media: { albumID: "a", selectedTrackID: "paris-night", tracks: [], extendedVideo: null },
      }),
      selected,
      true,
      null,
    );
    expect(next).toMatchObject({ key: "paris-night", position: 0, grid: null });
  });

  it("treats a missing or broken position as the start", () => {
    expect(playheadReport(album({ positionSeconds: undefined }), selected, true, null)?.position).toBe(0);
    expect(playheadReport(album({ positionSeconds: Number.NaN }), selected, true, null)?.position).toBe(0);
  });

  it("bobs to a stream in a host's frame, whose position and tempo the page cannot know", () => {
    expect(playheadReport(null, { albumSelected: false }, false, "Lofi")).toEqual({
      playing: true,
      position: 0,
      key: "frame:Lofi",
      grid: null,
    });
  });
});
