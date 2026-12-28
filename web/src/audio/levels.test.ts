import { describe, expect, it } from "vitest";
import { isPicture, LevelsAnalyser } from "./levels";
import { Analysis, bandRanges } from "./viz/analysis";

const QUIET = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0];

/** The drawing's own analysis over pictures that come every 66 ms, at 30 frames a second. */
function played(pictures: number[][]) {
  const analyser = new LevelsAnalyser();
  const { fftSize, frequencyBinCount, context } = analyser;
  const analysis = new Analysis(bandRanges(context.sampleRate, fftSize, frequencyBinCount));
  const freq = new Uint8Array(frequencyBinCount);
  const time = new Uint8Array(fftSize);
  let beats = 0;
  let now = 1000;
  for (const picture of pictures) {
    analyser.accept(picture);
    for (let frame = 0; frame < 2; frame += 1) {
      analyser.getByteFrequencyData(freq);
      analyser.getByteTimeDomainData(time);
      analysis.step(freq, time, now, 0.033);
      if (analysis.beatEvent) beats += 1;
      now += 33;
    }
  }
  return { analysis, beats, freq };
}

describe("levels from another computer's app", () => {
  it("takes only the ten small numbers", () => {
    expect(isPicture(QUIET)).toBe(true);
    expect(isPicture([31, 31, 15, 15, 15, 15, 15, 15, 15, 15])).toBe(true);
    for (const other of [
      null,
      "AAAA",
      [],
      QUIET.slice(1),
      [...QUIET, 0],
      [32, ...QUIET.slice(1)],
      [0.5, ...QUIET.slice(1)],
      [0, 0, 16, 0, 0, 0, 0, 0, 0, 0],
    ])
      expect(isPicture(other)).toBe(false);
  });

  it("draws the beat, the balance of low and high, and silence", () => {
    const shape = [15, 14, 12, 10, 8, 6, 5, 3];
    const music = Array.from({ length: 90 }, (_, index) => [
      index % 8 < 2 ? 27 : 22,
      index % 8 < 2 ? 27 : 12,
      ...shape,
    ]);
    const loud = played(music);
    // Six seconds with a kick about every half second.
    expect(loud.beats).toBeGreaterThanOrEqual(8);
    expect(loud.analysis.level).toBeGreaterThan(0.1);
    expect(loud.analysis.mid).toBeGreaterThan(loud.analysis.treble);
    expect(loud.analysis.treble).toBeGreaterThan(0.05);
    expect(loud.analysis.quiet).toBe(false);
    const bright = played(Array.from({ length: 60 }, () => [24, 2, 0, 0, 0, 2, 5, 9, 13, 15]));
    expect(bright.analysis.centroid()).toBeGreaterThan(loud.analysis.centroid());

    const still = played([...music, ...Array.from({ length: 90 }, () => QUIET)]);
    expect(still.freq.every((value) => value === 0)).toBe(true);
    expect(still.analysis.quiet).toBe(true);
  });
});
