// What the Mac app hands a page of an hz on another computer: ten small numbers, never samples (ADR 0147). Loudness and
// bass come about 15 times a second in 32 steps; how the sound is spread over eight octaves once a second in 16 steps.
// Here they become what the drawing reads from an AnalyserNode, so every style works from either.

/** What the drawing reads; an AnalyserNode is one. */
export type Listenable = {
  readonly frequencyBinCount: number;
  readonly fftSize: number;
  readonly context: { readonly sampleRate: number };
  getByteFrequencyData(array: Uint8Array<ArrayBuffer>): void;
  getByteTimeDomainData(array: Uint8Array<ArrayBuffer>): void;
};

const BANDS = 8;
const LOUDEST = 31;
const TALLEST = 15;
const LOW = 40;
const HIGH = 12_000;
/** The steps of loudness cover 60 dB (CoarseSpectrum.range in the app). */
const RANGE = 60;

const step = (value: unknown, most: number) =>
  typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= most;

/** Whether the app's answer is one picture of the sound: loudness, bass, then the bands from low to high. */
export function isPicture(value: unknown): value is number[] {
  return (
    Array.isArray(value) &&
    value.length === 2 + BANDS &&
    value.every((number, index) => step(number, index < 2 ? LOUDEST : TALLEST))
  );
}

export class LevelsAnalyser implements Listenable {
  readonly fftSize = 1024;
  readonly frequencyBinCount = 512;
  readonly context = { sampleRate: 48_000 };
  private loudness = 0;
  private bass = 0;
  private readonly target = new Float32Array(BANDS);
  /** The bands change once a second; they glide there, or the picture would jump. */
  private readonly shown = new Float32Array(BANDS);

  accept(picture: readonly number[]) {
    this.loudness = (picture[0] ?? 0) / LOUDEST;
    this.bass = (picture[1] ?? 0) / LOUDEST;
    for (let band = 0; band < BANDS; band += 1) this.target[band] = (picture[2 + band] ?? 0) / TALLEST;
  }

  getByteFrequencyData(array: Uint8Array<ArrayBuffer>) {
    for (let band = 0; band < BANDS; band += 1) {
      const shown = this.shown[band] ?? 0;
      this.shown[band] = shown + ((this.target[band] ?? 0) - shown) * 0.08;
    }
    const width = this.context.sampleRate / this.fftSize;
    for (let bin = 0; bin < array.length; bin += 1) {
      const place = (Math.log(Math.max(1, bin * width) / LOW) / Math.log(HIGH / LOW)) * BANDS - 0.5;
      array[bin] = Math.round(255 * Math.min(1, this.at(place)));
    }
  }

  getByteTimeDomainData(array: Uint8Array<ArrayBuffer>) {
    // Only the loudness is read from it: a flat line as far from the middle as the sound was loud.
    const amplitude = this.loudness > 0 ? 10 ** ((this.loudness * RANGE - RANGE) / 20) : 0;
    array.fill(Math.min(255, 128 + Math.round(127 * amplitude)));
  }

  /** The height at a place among the bands: the lowest two follow the bass, which has the beat; the rest the loudness. */
  private at(place: number): number {
    if (place < -0.5 || place > BANDS) return 0;
    const low = Math.max(0, Math.min(BANDS - 1, Math.floor(place)));
    const high = Math.min(BANDS - 1, low + 1);
    const part = Math.max(0, Math.min(1, place - low));
    const tones = ((this.shown[low] ?? 0) * (1 - part) + (this.shown[high] ?? 0) * part) * this.loudness;
    const beat = Math.max(0, Math.min(1, 2 - place));
    return tones * (1 - beat) + this.bass * beat;
  }
}
