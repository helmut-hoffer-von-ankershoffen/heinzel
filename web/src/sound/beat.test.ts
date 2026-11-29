import { describe, expect, it } from "vitest";
import {
  type BeatGrid,
  BOB_PX,
  beatsAt,
  gridFor,
  HOP_EVERY,
  HOP_PX,
  hopHeight,
  hops,
  type Playhead,
  playheadAt,
  positionAt,
} from "./beat";

const grid: BeatGrid = { bpm: 120, offsetSeconds: 0.25 };
const playing = (position: number, at = 0, beat: BeatGrid | null = grid): Playhead => ({
  playing: true,
  position,
  at,
  grid: beat,
  key: "berlin-morning",
});

describe("beat phase", () => {
  it("counts beats from the first beat at the grid's tempo", () => {
    expect(beatsAt(0.25, grid)).toBe(0);
    expect(beatsAt(0.75, grid)).toBe(1);
    expect(beatsAt(2.25, grid)).toBe(4);
    expect(beatsAt(0, grid)).toBe(-0.5);
  });

  it("each Heinzel hops at its own frequency: every beat, every half beat, every two beats", () => {
    expect(HOP_EVERY).toEqual([1, 0.5, 2]);
    // On a beat every figure is on the ground; between beats each is in the air at its own rhythm.
    for (const every of HOP_EVERY) expect(hopHeight(4, every)).toBeCloseTo(0);
    expect(hopHeight(4.5, 1)).toBeCloseTo(1);
    expect(hopHeight(4.25, 0.5)).toBeCloseTo(1);
    expect(hopHeight(4.5, 0.5)).toBeCloseTo(0);
    expect(hopHeight(5, 2)).toBeCloseTo(1);
    expect(hopHeight(5, 1)).toBeCloseTo(0);
  });

  it("stands still before the first beat", () => {
    expect(hopHeight(-0.5, 1)).toBe(0);
  });
});

describe("playhead", () => {
  it("advances with the clock while playing and holds while paused", () => {
    expect(positionAt(playing(10, 1000), 1500)).toBeCloseTo(10.5);
    expect(positionAt({ ...playing(10, 1000), playing: false }, 5000)).toBe(10);
  });

  it("re-anchors on a seek, a track change or play/pause, but keeps extrapolating through repeated reports", () => {
    const first = playheadAt(null, { playing: true, position: 10, key: "a", grid }, 1000);
    expect(first.at).toBe(1000);
    // The host repeats the same report while it plays: the anchor stays, so the clock keeps running.
    const same = playheadAt(first, { playing: true, position: 10, key: "a", grid }, 1800);
    expect(same).toBe(first);
    expect(positionAt(same, 1800)).toBeCloseTo(10.8);
    const seek = playheadAt(same, { playing: true, position: 42, key: "a", grid }, 2000);
    expect(positionAt(seek, 2000)).toBe(42);
    const track = playheadAt(seek, { playing: true, position: 0, key: "b", grid: null }, 2100);
    expect(track.key).toBe("b");
    expect(track.grid).toBeNull();
    const pause = playheadAt(track, { playing: false, position: 3, key: "b", grid: null }, 2200);
    expect(positionAt(pause, 9000)).toBe(3);
  });

  it("reads each track's grid from the catalog's web copy, none for an unknown track", () => {
    expect(gridFor(null)).toBeNull();
    expect(gridFor("no-such-track")).toBeNull();
  });
});

describe("hops", () => {
  it("is still when paused, stopped or under reduced motion", () => {
    expect(hops(null, 0, false)).toEqual(["", "", ""]);
    expect(hops({ ...playing(1), playing: false }, 0, false)).toEqual(["", "", ""]);
    expect(hops(playing(1), 0, true)).toEqual(["", "", ""]);
  });

  it("lifts each figure by its own hop, in pixels, with transforms only", () => {
    // 0.75 s is one beat after the first; a quarter beat later the half-beat Heinzel is at its top.
    const moves = hops(playing(0.875), 0, false);
    expect(moves[1]).toBe(`translate3d(0, ${(-HOP_PX * 0.6).toFixed(2)}px, 0)`);
    expect(moves[0]).toMatch(/^translate3d\(0, -\d+\.\d{2}px, 0\)$/);
    for (const move of moves) expect(move).not.toMatch(/top|margin|height/);
  });

  it("stays on the playback position: a seek moves the hops with it", () => {
    const before = hops(playing(10.5), 0, false);
    expect(hops(playing(10.5 + (2 * 60) / grid.bpm), 0, false)).toEqual(before);
    expect(hops(playing(10.75), 0, false)).not.toEqual(before);
  });

  it("bobs gently, staggered, when the track has no known tempo", () => {
    const moves = hops(playing(3.2, 0, null), 0, false);
    expect(new Set(moves).size).toBe(3);
    for (const move of moves) {
      const lift = Number(/-?\d+\.\d+/.exec(move)?.[0]);
      expect(Math.abs(lift)).toBeLessThanOrEqual(BOB_PX);
    }
  });
});
