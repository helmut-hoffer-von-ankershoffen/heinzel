// The sidebar Heinzels' beat: a playhead (the real playback position, its clock and the track's beat grid) and the hop
// each of the three figures makes on it. The grids are measured offline from the album audio
// (`scripts/album_beats.py`) and kept in `album-beats.json`; a track without one, and a stream whose tempo is unknown,
// gets a gentle bob instead. Pure functions: the caller owns the frame loop and writes the transforms.
import beats from "./album-beats.json";

export type BeatGrid = { readonly bpm: number; readonly offsetSeconds: number };

/** What plays, where, since when: `position` seconds at `at` (a `performance.now()` time), advancing while playing. */
export type Playhead = {
  readonly playing: boolean;
  readonly position: number;
  readonly at: number;
  readonly grid: BeatGrid | null;
  /** The track (or stream) the position belongs to. */
  readonly key: string;
};
export type PlayheadReport = Omit<Playhead, "at">;

/** Beats between hops, per figure: the first hops on every beat, the second on every half beat, the third every two. */
export const HOP_EVERY = [1, 0.5, 2] as const;
/** How high each figure hops at its top, over `HOP_PX`: the quick one stays low, the slow one goes highest. */
const HOP_SCALE = [1, 0.6, 1.3] as const;
/** The tallest hop on the 80 px strip the figures were drawn for. */
export const HOP_PX = 10;
/** The bob of a track without a known tempo: small, slow, staggered. */
export const BOB_PX = 2;
const BOB_HZ = 0.5;
const STILL = ["", "", ""];

const grids = beats.tracks as Record<string, BeatGrid | undefined>;

/** The measured grid of an album track, or null. */
export const gridFor = (trackID: string | null | undefined): BeatGrid | null => (trackID && grids[trackID]) || null;

/** Beats since the first one (negative before it). */
export const beatsAt = (seconds: number, grid: BeatGrid): number => ((seconds - grid.offsetSeconds) * grid.bpm) / 60;

/** Height of a hop every `every` beats, 0 (on the ground, on the beat) to 1 (its top, halfway to the next). */
export function hopHeight(beat: number, every: number): number {
  if (beat < 0) return 0;
  const phase = (beat / every) % 1;
  return Math.max(0, Math.sin(phase * Math.PI));
}

/** The playback position now, in seconds. */
export const positionAt = (playhead: Playhead, now: number): number =>
  playhead.playing ? playhead.position + Math.max(0, now - playhead.at) / 1000 : playhead.position;

/**
 * The playhead after a host report. Hosts repeat the same position until their next update, so a report that only
 * repeats the last one keeps the anchor (the clock keeps running); a seek, a new track, play or pause re-anchors.
 */
export function playheadAt(previous: Playhead | null, report: PlayheadReport, now: number): Playhead {
  if (
    previous &&
    previous.key === report.key &&
    previous.playing === report.playing &&
    previous.position === report.position &&
    previous.grid === report.grid
  )
    return previous;
  return { ...report, at: now };
}

/** One CSS transform per figure for this frame; empty strings while still. */
export function hops(playhead: Playhead | null, now: number, reduced: boolean, size = 1): string[] {
  if (!playhead?.playing || reduced) return STILL;
  const seconds = positionAt(playhead, now);
  const { grid } = playhead;
  return HOP_EVERY.map((every, index) => {
    const lift = grid
      ? hopHeight(beatsAt(seconds, grid), every) * HOP_PX * (HOP_SCALE[index] ?? 1)
      : (0.5 - 0.5 * Math.cos(2 * Math.PI * (seconds * BOB_HZ + index / HOP_EVERY.length))) * BOB_PX;
    return `translate3d(0, ${(-lift * size).toFixed(2)}px, 0)`;
  });
}
