// The microphone, for as long as somebody speaks (ADR 0230). What it hears stays in the memory of this page until hz
// has made words of it. It never goes to a recognition of the browser: some of those send it to a company.

/** What hz takes: 16,000 samples a second, 16 bits each, one channel. */
const RATE = 16_000;

/** Whether this page can record: only over https or on this very computer do browsers hand out a microphone. */
export const canRecord = (): boolean =>
  Boolean(globalThis.isSecureContext) &&
  typeof navigator.mediaDevices?.getUserMedia === "function" &&
  typeof globalThis.MediaRecorder === "function" &&
  typeof globalThis.AudioContext === "function";

export type Recording = {
  /** How loud it is now, 0 to 1. */
  level: () => number;
  /** Let go of the microphone and give what was heard. */
  finish: () => Promise<Blob>;
  /** Let go of the microphone and forget what was heard. */
  discard: () => void;
};

/** Listen from now on. `onEnd`: the microphone went away by itself, for example when it was unplugged. */
export async function record(signal: AbortSignal, onEnd: () => void): Promise<Recording> {
  // Made while the press still counts: later, an iPhone would keep it silent.
  const context = new AudioContext();
  let stream: MediaStream | undefined;
  const release = () => {
    for (const track of stream?.getTracks() ?? []) {
      track.onended = null;
      track.stop();
    }
    if (context.state !== "closed") void context.close().catch(() => {});
  };
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    signal.throwIfAborted(); // thrown away while the browser still asked
    void context.resume().catch(() => {});
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    context.createMediaStreamSource(stream).connect(analyser);
    const wave = new Uint8Array(analyser.fftSize);
    const recorder = new MediaRecorder(stream);
    const parts: Blob[] = [];
    recorder.ondataavailable = (event) => {
      if (event.data.size) parts.push(event.data);
    };
    for (const track of stream.getTracks()) track.onended = onEnd;
    recorder.start();
    return {
      level: () => {
        analyser.getByteTimeDomainData(wave);
        const power = wave.reduce((sum, value) => sum + ((value - 128) / 128) ** 2, 0) / wave.length;
        return Math.min(1, Math.sqrt(power) * 2);
      },
      finish: () =>
        new Promise((resolve) => {
          const give = () => {
            release();
            resolve(new Blob(parts, { type: recorder.mimeType }));
          };
          if (recorder.state === "inactive") return give();
          recorder.onstop = give;
          recorder.stop();
        }),
      discard: () => {
        recorder.ondataavailable = null;
        if (recorder.state !== "inactive") recorder.stop();
        parts.length = 0;
        release();
      },
    };
  } catch (error) {
    release();
    throw error;
  }
}

/** One channel of numbers from -1 to 1 as 16-bit samples, the low byte first. */
export function pcm(channels: Float32Array[], most: number): Uint8Array<ArrayBuffer> {
  const length = Math.min(channels[0]?.length ?? 0, most);
  const bytes = new Uint8Array(length * 2);
  const view = new DataView(bytes.buffer);
  for (let at = 0; at < length; at += 1) {
    let sum = 0;
    for (const channel of channels) sum += channel[at] ?? 0;
    const value = Math.max(-1, Math.min(1, sum / channels.length));
    view.setInt16(at * 2, Math.round(value * 32_767), true);
  }
  return bytes;
}

/** The recording as hz takes it, in base64. */
export async function forHz(recorded: Blob, mostSeconds: number): Promise<string> {
  // Whatever the browser recorded, this context gives it back at its own rate.
  const context = new OfflineAudioContext(1, 1, RATE);
  const sound = await context.decodeAudioData(await recorded.arrayBuffer());
  const channels = Array.from({ length: sound.numberOfChannels }, (_, channel) => sound.getChannelData(channel));
  const bytes = pcm(channels, mostSeconds * RATE);
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).replace(/^[^,]*,/, ""));
    reader.onerror = () => reject(reader.error ?? new Error("unreadable"));
    reader.readAsDataURL(new Blob([bytes]));
  });
}
