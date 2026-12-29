// Explicit, ephemeral browser capture. Audio never leaves the page and is never connected to speakers.
import { isPicture, LevelsAnalyser, type Listenable } from "./levels";

/** What the visualizer needs of a track: that it runs, and when it ended. */
type Running = EventTarget & Pick<MediaStreamTrack, "readyState" | "stop">;

export type CapturedAudio = {
  analyser: Listenable;
  stream: { getTracks(): Running[]; getAudioTracks(): Running[] };
  label: string;
  stop: () => void;
};

/** The desktop app's bridge: whether it can loop back system audio, and which source the next capture uses. */
type DesktopAudio = {
  /** "resume" restores system audio chosen before, without a click; the app answers "click" when it needs one. */
  nativeAudio?: (action: "start" | "resume" | "read" | "stop") => Promise<unknown>;
  systemAudio?: () => Promise<unknown>;
  /** The Mac app on an hz of another computer: the same actions, but "read" brings levels, never samples (./levels). */
  systemLevels?: (action: "available" | "start" | "resume" | "read" | "stop") => Promise<unknown>;
  audioSource?: (source: "workspace" | "system") => Promise<unknown>;
};
const desktopAudio = () => (globalThis as { heinzelDesktop?: DesktopAudio }).heinzelDesktop;

/** Whether this page runs in a desktop app that can answer `systemAudioAvailable` (the answer itself is async). */
export function hasDesktopAudio(): boolean {
  return typeof desktopAudio()?.systemAudio === "function" || typeof desktopAudio()?.systemLevels === "function";
}

/** Whether the app hands this page only levels, because its hz runs on another computer. */
export function hearsLevelsOnly(): boolean {
  return typeof desktopAudio()?.systemLevels === "function";
}

/** Whether the desktop app offers system audio here; false in every browser and wherever Electron cannot loop back. */
export async function systemAudioAvailable(): Promise<boolean> {
  try {
    const desktop = desktopAudio();
    return (await (desktop?.systemLevels ? desktop.systemLevels("available") : desktop?.systemAudio?.())) === true;
  } catch {
    return false;
  }
}

function untilAborted<T>(signal: AbortSignal, pending: Promise<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const abort = () => {
      signal.removeEventListener("abort", abort);
      reject(new DOMException("Capture cancelled", "AbortError"));
    };
    if (signal.aborted) abort();
    else signal.addEventListener("abort", abort, { once: true });
    void pending.then(
      (value) => {
        signal.removeEventListener("abort", abort);
        resolve(value);
      },
      (error: unknown) => {
        signal.removeEventListener("abort", abort);
        reject(error);
      },
    );
  });
}

/** The app restores system audio only after the person's click there (no earlier yes, or the platform's picker). */
export class AwaitingClick extends Error {
  constructor() {
    super("System audio starts after you choose it.");
    this.name = "AwaitingClick";
  }
}

const refused = () => new DOMException("System audio sharing was cancelled or unavailable.", "NotAllowedError");

/** Follow the app's levels at about the pace it makes them. There is no sound here, so no AudioContext either. */
async function captureLevels(
  signal: AbortSignal,
  levels: NonNullable<DesktopAudio["systemLevels"]>,
  resume: boolean,
): Promise<CapturedAudio> {
  const analyser = new LevelsAnalyser();
  let state: MediaStreamTrackState = "live";
  let timer: ReturnType<typeof setTimeout> | undefined;
  const stop = () => {
    if (state === "ended") return;
    state = "ended";
    clearTimeout(timer);
    signal.removeEventListener("abort", stop);
    void levels("stop").catch(() => undefined);
  };
  const track: Running = Object.defineProperties(new EventTarget(), {
    readyState: { get: () => state },
    stop: { value: stop },
  }) as Running;
  const poll = async () => {
    const picture = await levels("read").catch(() => null);
    if (state === "ended") return;
    if (!isPicture(picture)) {
      stop();
      track.dispatchEvent(new Event("ended"));
      return;
    }
    analyser.accept(picture);
    timer = setTimeout(() => void poll(), 50);
  };
  signal.addEventListener("abort", stop, { once: true });
  try {
    const started = await untilAborted(signal, levels(resume ? "resume" : "start"));
    if (started === "click") throw new AwaitingClick();
    if (started !== true) throw refused();
  } catch (error) {
    stop();
    throw error;
  }
  void poll();
  return { analyser, stream: { getTracks: () => [track], getAudioTracks: () => [track] }, label: "System audio", stop };
}

/** Read native PCM locally and feed the same analyser used by browser capture. */
async function captureNativeAudio(
  signal: AbortSignal,
  capture: NonNullable<DesktopAudio["nativeAudio"]>,
  resume: boolean,
): Promise<CapturedAudio> {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  analyser.smoothingTimeConstant = 0.75;
  const destination = context.createMediaStreamDestination();
  analyser.connect(destination);
  const stream = destination.stream;
  let closed = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let nextTime = 0;
  let sampleRate = 48_000;
  const stop = () => {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    signal.removeEventListener("abort", stop);
    for (const track of stream.getTracks()) track.stop();
    void capture("stop").catch(() => undefined);
    void context.close().catch(() => undefined);
  };
  const finish = () => {
    const tracks = stream.getTracks();
    stop();
    for (const track of tracks) track.dispatchEvent(new Event("ended"));
  };
  const poll = async () => {
    try {
      const result = await capture("read");
      if (closed) return;
      if (typeof result !== "string") {
        finish();
        return;
      }
      if (result) {
        const bytes = Uint8Array.from(atob(result), (char) => char.charCodeAt(0));
        const samples = new Float32Array(bytes.buffer);
        const buffer = context.createBuffer(1, samples.length, sampleRate);
        buffer.copyToChannel(samples, 0);
        const source = context.createBufferSource();
        source.buffer = buffer;
        source.connect(analyser);
        // Recover from scheduling delays without queuing stale audio behind the live signal.
        if (nextTime > context.currentTime + 0.25) {
          timer = setTimeout(() => void poll(), 32);
          return;
        }
        nextTime = Math.max(context.currentTime + 0.02, nextTime);
        source.start(nextTime);
        nextTime += buffer.duration;
      }
      timer = setTimeout(() => void poll(), 32);
    } catch {
      if (!closed) finish();
    }
  };
  signal.addEventListener("abort", stop, { once: true });
  try {
    const resumed = context.resume().then(
      () => true,
      () => false,
    );
    const started = await untilAborted(signal, capture(resume ? "resume" : "start"));
    if (started === "click") throw new AwaitingClick();
    if (
      closed ||
      (started !== true &&
        (typeof started !== "number" || started < 8_000 || started > 192_000 || !Number.isFinite(started)))
    )
      throw refused();
    if (typeof started === "number") sampleRate = started;
    if (!(await untilAborted(signal, resumed)) || closed) throw new Error("Audio could not start. Try again.");
    void poll();
    return { analyser, stream, label: "System audio", stop };
  } catch (error) {
    stop();
    throw error;
  }
}

/**
 * Ask the browser for a shared tab/display with audio; availability belongs to the browser and OS. In the desktop app
 * `system` loops back all sound the computer plays (its own consent, no picker); otherwise the workspace is shared.
 */
export async function captureAudio(signal: AbortSignal, system = false, resume = false): Promise<CapturedAudio> {
  if (signal.aborted) throw new DOMException("Capture cancelled", "AbortError");
  const levels = system ? desktopAudio()?.systemLevels : undefined;
  if (levels) return captureLevels(signal, levels, resume);
  const native = system ? desktopAudio()?.nativeAudio : undefined;
  if (native && globalThis.AudioContext) return captureNativeAudio(signal, native, resume);
  // Only the native app can restore system audio without a click.
  if (resume) throw new AwaitingClick();
  if (!navigator.mediaDevices?.getDisplayMedia || !globalThis.AudioContext)
    // NotSupportedError, like a browser that has the call but cannot share: the pane then stops offering it.
    throw new DOMException(
      "Audio sharing is unavailable. Your browser or operating system may not support audio capture.",
      "NotSupportedError",
    );
  const context = new AudioContext();
  let stream: MediaStream | undefined;
  let source: MediaStreamAudioSourceNode | undefined;
  let analyser: AnalyserNode | undefined;
  let closed = false;
  const stoppedTracks = new Set<MediaStreamTrack>();
  const stopTrack = (track: MediaStreamTrack) => {
    if (stoppedTracks.has(track)) return;
    stoppedTracks.add(track);
    track.stop();
  };
  const stop = () => {
    signal.removeEventListener("abort", stop);
    for (const track of stream?.getTracks() ?? []) stopTrack(track);
    stream = undefined;
    source?.disconnect();
    source = undefined;
    analyser?.disconnect();
    analyser = undefined;
    if (!closed) {
      closed = true;
      void context.close().catch(() => undefined);
    }
  };
  signal.addEventListener("abort", stop, { once: true });
  try {
    // Hints keep this tab (including its embedded player) available; the person still chooses the source.
    const options = {
      video: { displaySurface: "browser" },
      audio: true,
      systemAudio: "include",
      preferCurrentTab: true,
      selfBrowserSurface: "include",
    };
    // The desktop app arms the source of this one capture first; a refused system choice never falls back silently.
    const desktop = desktopAudio();
    if (system && !desktop?.audioSource)
      throw new Error("System audio is not available in this app. Choose another source.");
    if (desktop?.audioSource) {
      const armed = await untilAborted(signal, desktop.audioSource(system ? "system" : "workspace"));
      if (system && armed !== true)
        throw new Error("System audio is not available in this app. Choose another source.");
      if (signal.aborted || closed) throw new DOMException("Capture cancelled", "AbortError");
    }
    // Request the browser picker first in the initiating click, then resume analysis before activation expires.
    const sharing = navigator.mediaDevices.getDisplayMedia(options);
    // Browsers cannot cancel a native chooser: settle Stop now and release a stream if it is granted later.
    void sharing.then(
      (late) => {
        if (closed) for (const track of late.getTracks()) stopTrack(track);
      },
      () => undefined,
    );
    const resumed = context.resume().then(
      () => true,
      () => false,
    );
    stream = await untilAborted(signal, sharing);
    // The chooser requires video, but analysis needs only audio. Never retain screen imagery.
    for (const track of stream.getTracks()) if (track.kind === "video") stopTrack(track);
    if (signal.aborted || closed) throw new DOMException("Capture cancelled", "AbortError");
    const liveTracks = () => {
      // The OS may return an already-ended track or it may end while audio activation is pending.
      const tracks = stream?.getAudioTracks().filter((track) => track.readyState === "live") ?? [];
      if (!tracks.length)
        throw new Error(
          `No audio was shared. Your browser or operating system may not offer audio for this source.${system ? "" : " Choose a tab with Share audio, or stop sharing."}`,
        );
      return tracks;
    };
    liveTracks();
    if (!(await untilAborted(signal, resumed))) throw new Error("Audio could not start. Stop sharing, then try again.");
    if (signal.aborted || closed) throw new DOMException("Capture cancelled", "AbortError");
    const tracks = liveTracks();
    source = context.createMediaStreamSource(new MediaStream(tracks));
    analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    analyser.smoothingTimeConstant = 0.75;
    source.connect(analyser);
    return {
      analyser,
      stream,
      label: system ? "System audio" : (tracks[0]?.label || "Shared audio").slice(0, 200),
      stop,
    };
  } catch (error) {
    stop(); // Also stops a stream returned after an earlier cancellation closed the AudioContext.
    throw error;
  }
}

/**
 * Listen with the microphone (already granted to the app, or asked once by the browser). It hears speakers and the
 * room, at lower fidelity than Heinzel's own sound. Processing is off so music is not flattened; nothing is recorded,
 * stored or uploaded, and the audio is never connected to the speakers.
 */
export async function captureMicrophone(signal: AbortSignal): Promise<CapturedAudio> {
  if (signal.aborted) throw new DOMException("Capture cancelled", "AbortError");
  if (!navigator.mediaDevices?.getUserMedia || !globalThis.AudioContext)
    throw new Error("The microphone is unavailable in this browser.");
  const context = new AudioContext();
  let stream: MediaStream | undefined;
  let source: MediaStreamAudioSourceNode | undefined;
  let closed = false;
  const stop = () => {
    signal.removeEventListener("abort", stop);
    for (const track of stream?.getTracks() ?? []) track.stop();
    stream = undefined;
    source?.disconnect();
    source = undefined;
    if (!closed) {
      closed = true;
      void context.close().catch(() => undefined);
    }
  };
  signal.addEventListener("abort", stop, { once: true });
  try {
    const permission = navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    });
    void permission.then(
      (late) => {
        if (closed) for (const track of late.getTracks()) track.stop();
      },
      () => undefined,
    );
    stream = await untilAborted(signal, permission);
    if (signal.aborted || closed) throw new DOMException("Capture cancelled", "AbortError");
    await untilAborted(signal, context.resume());
    if (signal.aborted || closed) throw new DOMException("Capture cancelled", "AbortError");
    source = context.createMediaStreamSource(stream);
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    analyser.smoothingTimeConstant = 0.75;
    source.connect(analyser);
    return { analyser, stream, label: "Microphone", stop };
  } catch (error) {
    stop();
    throw error;
  }
}
