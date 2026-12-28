import {
  AudioLines,
  BarChart3,
  Check,
  CircleDot,
  Mic,
  MicOff,
  MonitorSpeaker,
  PanelLeftOpen,
  Settings2,
  Sparkles,
  Speaker,
  Users,
} from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { requestMenuAction } from "@/about/menu";
import { FooterItem, type State } from "@/components/FooterItem";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import type { HeinzelLook } from "@/components/heinzel";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { type Segment, SegmentedControl } from "@/components/ui/segmented";
import { Switch } from "@/components/ui/switch";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { usePlayhead } from "@/sound/playhead";
import {
  BANDS,
  bandEdges,
  canvasSize,
  createState,
  drawAurora,
  FRAME_MS,
  isSettled,
  readPalette,
  SOFTWARE_MAX_PIXELS,
  stepState,
} from "./aurora";
import {
  type CapturedAudio,
  captureAudio,
  captureMicrophone,
  hasDesktopAudio,
  hearsLevelsOnly,
  systemAudioAvailable,
} from "./capture";
import { useOwnAudio } from "./own";
import { useBeatHops } from "./useBeatHops";
import { Analysis, bandRanges } from "./viz/analysis";
import { watchTheme } from "./viz/color";
import { drawHalo } from "./viz/halo";
import { MAX_REPLACEMENTS, SOFTWARE_AFTER, watchLost } from "./viz/lost";
import { drawRail } from "./viz/rail";
import { STYLES, setMaster, setStyle, styleOn, useVizSettings, type VizStyle } from "./viz/settings";
import { useVizStage } from "./viz/stage";
import { createSwarm, drawSwarm, stepSwarm, swarmSettled } from "./viz/swarm";
import { readVizTheme } from "./viz/theme";

export { spectrumLevel } from "./aurora";

/**
 * What the person last chose to listen to; "off" is remembered too, so nothing resumes until they pick a source.
 * "system" is offered only when the native host reports it can capture system audio; it is an extra opt-in,
 * never the default. Once chosen, the app restores it on its next start without a click (5325r).
 */
type Source = "off" | "mic" | "tab" | "system";
type Listening = Exclude<Source, "off">;
type Remembered = Source | null;
const SOURCE_KEY = "hz.audio.source";

function readSource(): Remembered {
  try {
    const saved = localStorage.getItem(SOURCE_KEY);
    return saved === "tab" || saved === "mic" || saved === "off" || saved === "system" ? saved : null;
  } catch {
    return null;
  }
}

function remember(source: Source) {
  try {
    localStorage.setItem(SOURCE_KEY, source);
  } catch {
    // the choice just isn't remembered
  }
}

/** The Heinzel who listens inside the Halo, and the three who play along in the Swarm (bass, mids, treble). */
const LISTENER: HeinzelLook = { age: "young", hat: "teal", shirt: "rose", build: "slim" };
const CREW: HeinzelLook[] = [
  { age: "grown", hat: "red", shirt: "green" },
  { age: "young", hat: "rust", shirt: "blue" },
  { age: "old", hat: "purple", shirt: "slate", build: "slim" },
];

const NO_SHARED = "Shared audio is not offered by this browser.";
const UNSHARED_KEY = "hz.audio.unshared";
const NO_SYSTEM = "System audio does not work on this computer, so it is no longer offered.";
const NO_SYSTEM_KEY = "hz.audio.nosystem";

/** System audio failed for a reason a retry cannot fix: not offered again this session. */
function systemFailed(): boolean {
  try {
    return sessionStorage.getItem(NO_SYSTEM_KEY) === "1";
  } catch {
    return false;
  }
}

function markNoSystem() {
  try {
    sessionStorage.setItem(NO_SYSTEM_KEY, "1");
  } catch {
    // The next try can offer system audio again.
  }
}

type AppBridge = { clientFlavor?: string; clientOS?: string; mobileWorkspace?: boolean };
const appBridge = () => (window as Window & { heinzelDesktop?: AppBridge }).heinzelDesktop;

/** The Swift app, on a Mac, an iPhone or an iPad. */
const inNativeApp = () => appBridge()?.clientFlavor === "native" || appBridge()?.mobileWorkspace === true;

const inMacApp = () => appBridge()?.clientFlavor === "native" && appBridge()?.clientOS === "macOS";

/** Why system audio is not among the sources: `null` while it is offered or the app has not answered. */
function systemMissing(system: boolean | null): string | null {
  if (!hasDesktopAudio())
    return inMacApp()
      ? "This version of the Mac app offers system audio only for the hz on this Mac. Update the app to use it here."
      : "System audio works only in the desktop app.";
  if (system !== false || appBridge()?.mobileWorkspace) return null;
  if (systemFailed()) return NO_SYSTEM;
  // Every Mac this app runs on can capture; a no there is about this moment. Elsewhere it stays a no.
  return inMacApp()
    ? "The app cannot offer system audio here at the moment."
    : "The app cannot offer system audio on this computer.";
}

/** A system audio failure that asking again cannot fix: not a decline or a cancel. */
function systemBroken(error: unknown) {
  // In the Swift app a start can fail for a moment (its audio session, the picker, the page's own audio). One such
  // failure must not take system audio away for as long as the page is open; only a definite unsupported result does.
  if (inNativeApp()) return error instanceof DOMException && error.name === "NotSupportedError";
  return !(error instanceof DOMException && (error.name === "NotAllowedError" || error.name === "AbortError"));
}

/** Whether this device can listen with a microphone: getUserMedia exists, and only in a secure context (https or
 * localhost), where browsers offer it at all. */
export function canListen(): boolean {
  return Boolean(globalThis.isSecureContext) && typeof navigator.mediaDevices?.getUserMedia === "function";
}

/** Whether the page can draw a style at all: every style paints on a 2D canvas. */
export function canDraw(): boolean {
  return typeof HTMLCanvasElement !== "undefined" && typeof HTMLCanvasElement.prototype.getContext === "function";
}

const workspaceAudioCapability = () =>
  (window as Window & { heinzelDesktop?: { workspaceAudio?: boolean } }).heinzelDesktop?.workspaceAudio;

/** Offer only sources supported by the native shell or browser, accounting for earlier rejection by a browser. */
export function canShareAudio(): boolean {
  if (workspaceAudioCapability() === false) return false;
  if (typeof navigator.mediaDevices?.getDisplayMedia !== "function") return false;
  try {
    return sessionStorage.getItem(UNSHARED_KEY) !== "1";
  } catch {
    return true;
  }
}

function markUnshared() {
  try {
    sessionStorage.setItem(UNSHARED_KEY, "1");
  } catch {
    // The next try can offer shared audio again.
  }
}

/** The browser cannot share at all, as opposed to the person cancelling or refusing. */
const unsupported = (error: unknown) =>
  (error instanceof DOMException && error.name === "NotSupportedError") || error instanceof TypeError;

/** A declined or failed system audio request: one plain line; the pane and the prompt offer Try again. */
function systemProblem(error: unknown) {
  if (error instanceof DOMException && (error.name === "NotAllowedError" || error.name === "AbortError"))
    return "System audio was not allowed.";
  return error instanceof Error ? error.message : "System audio is unavailable.";
}

/** A refused or missing microphone, in the microphone's own words: what happened and where it is allowed. */
function microphoneProblem(error: unknown) {
  if (error instanceof DOMException && error.name === "AbortError") return "The microphone request was cancelled.";
  if (error instanceof DOMException && (error.name === "NotAllowedError" || error.name === "SecurityError"))
    return "The microphone was not allowed. Allow it for this site in your browser's settings, then choose Microphone again.";
  if (error instanceof DOMException && (error.name === "NotFoundError" || error.name === "NotReadableError"))
    return "No microphone could be used. Connect one or close the app that is using it, then choose Microphone again.";
  return error instanceof Error ? error.message : "The microphone is unavailable.";
}

function captureProblem(error: unknown) {
  if (error instanceof DOMException && error.name === "AbortError") return "Audio sharing was cancelled.";
  if (error instanceof DOMException && error.name === "NotAllowedError")
    return "Audio sharing was cancelled or blocked.";
  return error instanceof Error ? error.message : "Audio sharing is unavailable.";
}

/**
 * The audio visualizations: one analyser and one render loop feed every style that is switched on. Heinzel's own sound
 * is analysed in the page with no prompt; music in a host's frame (YouTube) needs the person's consent, asked once,
 * inline, using an available source. Nothing is captured before a click (a microphone already allowed may be resumed),
 * and nothing is scheduled while the sound is silent, the page hidden or every style off.
 */
export function AudioVisualizer({
  enabled = true,
  compact = false,
}: {
  readonly enabled?: boolean;
  readonly compact?: boolean;
}) {
  const own = useOwnAudio();
  const settings = useVizSettings();
  const [remembered, setRemembered] = useState<Remembered>(readSource);
  const [session, setSession] = useState<CapturedAudio | null>(null);
  const [requesting, setRequesting] = useState<Listening | null>(null);
  const [problem, setProblem] = useState("");
  const [sharing, setSharing] = useState(canShareAudio);
  /**
   * Whether the native host supports system audio: null while it is asked. Workspace audio stays the default
   * source; where system capture exists, it is an explicit choice; the Mac app keeps that yes across starts.
   */
  const [system, setSystem] = useState<boolean | null>(() => (hasDesktopAudio() ? null : false));
  const systemOffered = system === true;
  const [listenable] = useState(canListen);
  const [drawable] = useState(canDraw);
  const [notice, setNotice] = useState("");
  const [hasSignal, setHasSignal] = useState(false);
  /**
   * Bumped when a lost canvas context does not come back: every canvas is keyed by it, so React mounts new elements
   * with new contexts. After `SOFTWARE_AFTER` replacements they draw in memory, off the GPU that keeps failing, at
   * fewer pixels; after `MAX_REPLACEMENTS` a context that is lost again stays lost instead of remounting forever.
   */
  const [canvasGeneration, setCanvasGeneration] = useState(0);
  const software = canvasGeneration >= SOFTWARE_AFTER;
  const current = useRef<CapturedAudio | null>(null);
  const request = useRef<AbortController | null>(null);
  const generation = useRef(0);
  const resumed = useRef(false);
  const auroraCanvas = useRef<HTMLCanvasElement>(null);
  const railCanvas = useRef<HTMLCanvasElement>(null);
  const haloCanvas = useRef<HTMLCanvasElement>(null);
  const haloBust = useRef<HTMLDivElement>(null);
  const swarmCanvas = useRef<HTMLCanvasElement>(null);
  const swarmFigures = useRef<(HTMLDivElement | null)[]>([]);
  const masterId = useId();
  const rootElement = useRef<HTMLDivElement>(null);
  const stop = useCallback(() => {
    generation.current += 1;
    request.current?.abort();
    request.current = null;
    current.current?.stop();
    current.current = null;
    setSession(null);
    setHasSignal(false);
    setRequesting(null);
  }, []);
  useEffect(() => {
    if (!enabled || !settings.master) stop();
  }, [enabled, settings.master, stop]);
  useEffect(
    () => () => {
      generation.current += 1;
      request.current?.abort();
      current.current?.stop();
    },
    [],
  );
  /**
   * Listen to `kind`, switching live: the new source is asked for first, and the one running is stopped only once the
   * new one is granted, so a cancelled or refused prompt leaves the old source playing.
   */
  const start = useCallback(
    async (kind: Listening, resume = false) => {
      const revision = ++generation.current;
      request.current?.abort();
      const controller = new AbortController();
      request.current = controller;
      setRequesting(kind);
      setProblem("");
      try {
        const captured = await (kind === "mic"
          ? captureMicrophone(controller.signal)
          : resume
            ? captureAudio(controller.signal, true, true)
            : captureAudio(controller.signal, kind === "system"));
        if (generation.current !== revision || controller.signal.aborted) {
          captured.stop();
          return;
        }
        const previous = current.current;
        request.current = null;
        current.current = captured;
        setSession(captured);
        setHasSignal(false);
        previous?.stop();
        setRequesting(null);
        setRemembered(kind);
        remember(kind);
      } catch (error) {
        if (generation.current !== revision) return;
        setRequesting(null);
        // A restore the app cannot do without a click (no earlier yes: AwaitingClick; an older app without "resume")
        // keeps the choice and says nothing: the pane and the prompt still offer it. A refusal, by the person or the
        // OS, shows its reason below, once.
        if (resume && !(error instanceof DOMException)) return;
        if (kind === "tab" && unsupported(error)) {
          // The person may choose another source explicitly.
          markUnshared();
          setSharing(false);
          setNotice(NO_SHARED);
          return;
        }
        if (kind === "system" && systemBroken(error)) {
          // Offered but not working here (unsupported, no audio track, device error): no retry dead end; the other
          // sources come back with one line. A prior microphone choice must not turn this failure into a new capture.
          if (remembered === "system") {
            setRemembered("off");
            remember("off");
          }
          markNoSystem();
          setSystem(false);
          setProblem("");
          setNotice(NO_SYSTEM);
          return;
        }
        setProblem(
          kind === "system" ? systemProblem(error) : kind === "mic" ? microphoneProblem(error) : captureProblem(error),
        );
      }
    },
    [remembered],
  );
  const choose = useCallback(
    (source: Source) => {
      if (source === "off") {
        resumed.current = true;
        stop();
        setProblem("");
        setRemembered("off");
        remember("off");
        return;
      }
      if (source === "system" && (!systemOffered || current.current?.label === "System audio")) return;
      if (source === "tab" && !canShareAudio()) {
        // The pressed choice leaves the pane; if its whole group goes with it, keep the keyboard on the trigger.
        const root = rootElement.current;
        requestAnimationFrame(() => {
          if (!document.activeElement || document.activeElement === document.body)
            root?.querySelector<HTMLButtonElement>("button")?.focus();
        });
        setSharing(false);
        setNotice(NO_SHARED);
        return;
      }
      // This explicit choice takes precedence over a pending automatic microphone resume.
      resumed.current = true;
      setNotice("");
      void start(source);
    },
    [start, stop, systemOffered],
  );
  useEffect(() => {
    if (!hasDesktopAudio()) return;
    let live = true;
    let offered = false;
    // Asked again when the window comes to the front: an app that was still switching to this workspace said no.
    const ask = () => {
      if (offered || systemFailed()) {
        if (!offered) setSystem(false);
        return;
      }
      void systemAudioAvailable().then((available) => {
        if (!live) return;
        offered ||= available;
        setSystem(offered && !systemFailed());
      });
    };
    ask();
    if (inMacApp()) window.addEventListener("focus", ask);
    return () => {
      live = false;
      window.removeEventListener("focus", ask);
    };
  }, []);
  useEffect(() => {
    if (!session) return;
    const tracks = session.stream.getTracks();
    const ended = () => {
      if (current.current !== session) return;
      if (!request.current) {
        stop();
        return;
      }
      session.stop();
      current.current = null;
      setSession(null);
      setHasSignal(false);
    };
    for (const track of tracks) track.addEventListener("ended", ended, { once: true });
    if (session.stream.getAudioTracks().every((track) => track.readyState === "ended")) ended();
    return () => {
      for (const track of tracks) track.removeEventListener("ended", ended);
    };
  }, [session, stop]);
  // System audio chosen before listens again when the app starts, without a click and once per page: a refusal
  // shows its reason and is not asked again until the person chooses it (5325r).
  useEffect(() => {
    if (!enabled || !settings.master || !systemOffered || session || requesting) return;
    if (remembered !== "system" || resumed.current) return;
    resumed.current = true;
    void start("system", true);
  }, [enabled, settings.master, systemOffered, session, requesting, remembered, start]);
  // A microphone the person already allowed and chose before listens again without another question.
  const framed = own.mode === "frame";
  // Resume at most once per page and only before a new source is chosen.
  useEffect(() => {
    if (
      !enabled ||
      !settings.master ||
      !framed ||
      !listenable ||
      session ||
      requesting ||
      remembered !== "mic" ||
      resumed.current
    )
      return;
    let cancelled = false;
    void navigator.permissions
      ?.query({ name: "microphone" as PermissionName })
      .then((status) => {
        if (cancelled || resumed.current || status.state !== "granted") return;
        resumed.current = true;
        void start("mic");
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [enabled, settings.master, framed, listenable, session, requesting, remembered, start]);
  const ownAnalyser = own.mode === "analysed" ? own.analyser : null;
  const analyser = session?.analyser ?? ownAnalyser;
  const microphone = session?.label === "Microphone";
  const stage = useVizStage();
  const stageElement = stage?.playful ? stage.element : null;
  const railOn = styleOn(settings, "spectrum");
  const auroraOn = styleOn(settings, "aurora");
  // The Heinzel styles stand in the sidebar's gap above the player, only while the Heinzels play along.
  const haloOn = styleOn(settings, "halo") && stageElement !== null;
  const swarmOn = styleOn(settings, "swarm") && stageElement !== null;
  // The album and streams play where the page cannot listen without a capture: the Swarm then hops on the playback
  // position and the track's measured beat (a gentle bob without one), with or without an analyser.
  const playhead = usePlayhead();
  const beatSwarm = swarmOn && enabled && playhead.present;
  useBeatHops(swarmFigures, playhead, stageElement, beatSwarm);
  const drawing = Boolean(analyser) && (railOn || auroraOn);
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new stage or canvas generation remounts the canvases
  useEffect(() => {
    if (!analyser || (!railOn && !auroraOn && !haloOn && !swarmOn)) return;
    const rail = railOn ? railCanvas.current : null;
    const sky = auroraOn ? auroraCanvas.current : null;
    const ring = haloOn ? haloCanvas.current : null;
    const crowd = swarmOn ? swarmCanvas.current : null;
    const options: CanvasRenderingContext2DSettings | undefined = software ? { willReadFrequently: true } : undefined;
    const railContext = rail?.getContext("2d", options) ?? null;
    const skyContext = sky?.getContext("2d", options) ?? null;
    const ringContext = ring?.getContext("2d", options) ?? null;
    const crowdContext = crowd?.getContext("2d", options) ?? null;
    if (!railContext && !skyContext && !ringContext && !crowdContext) return;
    const swarm = createSwarm(Date.now() | 0);
    const figures = () => swarmFigures.current.filter((figure): figure is HTMLDivElement => figure !== null);
    const freq = new Uint8Array(analyser.frequencyBinCount);
    const time = typeof analyser.getByteTimeDomainData === "function" ? new Uint8Array(analyser.fftSize || 2048) : null;
    const sampleRate = analyser.context?.sampleRate ?? 48000;
    const analysis = new Analysis(bandRanges(sampleRate, freq.length * 2, freq.length));
    const edges = bandEdges(freq.length, BANDS);
    const aurora = createState(Date.now() | 0);
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    let palette = readPalette();
    let theme = readVizTheme();
    let frame = 0;
    let timer = 0;
    let last = 0;
    let lastSound = -Infinity;
    let audible = false;
    let railSize = { width: 0, height: 0 };
    let skySize = { width: 0, height: 0 };
    let resting = false;
    let ringSize = { width: 0, height: 0 };
    let crowdSize = { width: 0, height: 0 };
    const fitted = (
      element: HTMLCanvasElement,
      context: CanvasRenderingContext2D,
      size: { width: number; height: number },
    ) =>
      size.width !== Math.max(1, element.clientWidth) || size.height !== Math.max(1, element.clientHeight)
        ? sizeOf(element, context)
        : size;
    const drawHeinzels = (dt: number, reduced: boolean) => {
      if (ring && ringContext) {
        const before = ringSize;
        ringSize = fitted(ring, ringContext, ringSize);
        // The listener's bust fills the ring at any stage size (the ring's radius is 26 % of the shorter side).
        if (ringSize !== before && haloBust.current) {
          const bust = `${Math.round(Math.min(ringSize.width, ringSize.height) * 0.45)}px`;
          haloBust.current.style.width = bust;
          haloBust.current.style.height = bust;
        }
        const scale = drawHalo(ringContext, analysis, theme, ringSize.width, ringSize.height, reduced);
        if (haloBust.current) haloBust.current.style.transform = scale === 1 ? "" : `scale(${scale.toFixed(3)})`;
      }
      if (crowd && crowdContext) {
        crowdSize = fitted(crowd, crowdContext, crowdSize);
        // The figures stand 70 % of the stage high; their moves and sparks scale with it (1 on the 80 px strip).
        const size = Math.max(1, Math.min(2.4, crowdSize.height / 80));
        const moves = stepSwarm(swarm, analysis, dt, reduced, size);
        const standing = figures();
        // A playhead owns the figures' hops (useBeatHops); the analysis still lights and sparks them.
        const beat = playhead.ref.current;
        if (!beat)
          standing.forEach((figure, index) => {
            const move = moves[index] ?? "none";
            figure.style.transform = move === "none" ? "" : move;
          });
        else if (!beat.playing) for (const figure of standing) figure.style.transform = "";
        const centres = standing.map((figure) => figure.offsetLeft + figure.offsetWidth / 2);
        drawSwarm(crowdContext, swarm, analysis, theme, crowdSize.width, crowdSize.height, centres, dt, reduced, size);
      }
    };
    const sizeOf = (element: HTMLCanvasElement, context: CanvasRenderingContext2D) => {
      const width = Math.max(1, element.clientWidth);
      const height = Math.max(1, element.clientHeight);
      const next = canvasSize(width, height, window.devicePixelRatio, software ? SOFTWARE_MAX_PIXELS : undefined);
      if (element.width !== next.width || element.height !== next.height) {
        element.width = next.width;
        element.height = next.height;
      }
      context.setTransform(next.width / width, 0, 0, next.height / height, 0, 0);
      return { width, height };
    };
    // The measured spectrum position, on the drawing's own element: the browser test asserts the real signal path
    // with it, and its failure log can tell a dead analyser from a drawing problem.
    const probe = rail ?? sky;
    if (probe) probe.dataset.vizSampleRate = String(sampleRate);
    const publish = () => {
      if (!probe) return;
      const centre = analysis.centroid().toFixed(3);
      if (probe.dataset.vizCentroid !== centre) probe.dataset.vizCentroid = centre;
    };
    const sample = (now: number, dt: number) => {
      analyser.getByteFrequencyData(freq);
      if (time) analyser.getByteTimeDomainData(time);
      let sound = false;
      for (const value of freq) {
        if (value > 0) {
          sound = true;
          break;
        }
      }
      if (sound) lastSound = now;
      const detected = now - lastSound < 2000;
      if (detected !== audible) {
        audible = detected;
        setHasSignal(detected);
      }
      analysis.step(freq, time, now, dt);
      publish();
      return sound;
    };
    const sleep = () => {
      // After two quiet seconds the aurora clears and the rail rests as a dim, still ladder; the loop stops.
      // The loop can settle before sample()'s detection window ends, so report the silence here: otherwise the
      // status would keep saying "Visualizing" while nothing is drawn.
      if (audible) {
        audible = false;
        setHasSignal(false);
      }
      resting = true;
      analysis.rest();
      swarm.sparks = [];
      drawHeinzels(0, true);
      publish();
      if (rail && railContext) {
        railSize = sizeOf(rail, railContext);
        drawRail(railContext, analysis, theme, railSize.width, railSize.height, true);
      }
      if (sky && skyContext) {
        skyContext.setTransform(1, 0, 0, 1, 0, 0);
        skyContext.clearRect(0, 0, sky.width, sky.height);
      }
      const poll = () => {
        timer = 0;
        if (document.visibilityState === "hidden") return;
        analyser.getByteFrequencyData(freq);
        if (freq.some((value) => value > 0)) {
          last = 0;
          lastSound = performance.now();
          frame = requestAnimationFrame(paint);
        } else timer = window.setTimeout(poll, 300);
      };
      // A repeated rest frame must keep the pending poll's handle for cleanup.
      if (!timer) timer = window.setTimeout(poll, 300);
    };
    const paint = (now: number) => {
      frame = 0;
      if (document.visibilityState === "hidden") return;
      const slow = reduced.matches;
      if (now - last < (slow ? 250 : FRAME_MS - 1)) {
        frame = requestAnimationFrame(paint);
        return;
      }
      const dt = last ? Math.min(0.1, (now - last) / 1000) : 1 / 60;
      last = now;
      resting = false;
      sample(now, dt);
      if (rail && railContext) {
        if (railSize.width !== Math.max(1, rail.clientWidth) || railSize.height !== Math.max(1, rail.clientHeight))
          railSize = sizeOf(rail, railContext);
        drawRail(railContext, analysis, theme, railSize.width, railSize.height, slow);
      }
      if (sky && skyContext) {
        if (skySize.width !== Math.max(1, sky.clientWidth) || skySize.height !== Math.max(1, sky.clientHeight))
          skySize = sizeOf(sky, skyContext);
        stepState(aurora, freq, edges, dt, now, {
          reduced: slow,
          floor: microphone,
          width: skySize.width,
          height: skySize.height,
        });
        drawAurora(skyContext, aurora, palette, skySize.width, skySize.height);
      }
      drawHeinzels(dt, slow);
      lost.check();
      const settled = (!sky || isSettled(aurora)) && (!crowd || swarmSettled(swarm));
      if (settled && analysis.quiet && now - lastSound > 1500) sleep();
      else frame = requestAnimationFrame(paint);
    };
    const visibility = () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
      frame = 0;
      timer = 0;
      last = 0;
      if (document.visibilityState !== "hidden") frame = requestAnimationFrame(paint);
    };
    // Colours follow the theme live: light/dark, a plugin theme or its daypart variant re-colour the next frame, and
    // the resting rail is redrawn at once.
    const unwatch = watchTheme(() => {
      palette = readPalette();
      theme = readVizTheme();
      if (resting && rail && railContext) drawRail(railContext, analysis, theme, railSize.width, railSize.height, true);
      if (resting) drawHeinzels(0, true);
    });
    // A canvas whose context the browser lost (a GPU reset, memory pressure) comes back blank with its transform
    // reset: fit every canvas again and draw at once, so a style never stays empty while the sound plays or rests.
    const canvases = [rail, sky, ring, crowd].filter((element): element is HTMLCanvasElement => element !== null);
    const restored = () => {
      railSize = skySize = ringSize = crowdSize = { width: 0, height: 0 };
      if (resting) {
        if (rail && railContext) {
          railSize = sizeOf(rail, railContext);
          drawRail(railContext, analysis, theme, railSize.width, railSize.height, true);
        }
        drawHeinzels(0, true);
      } else if (!frame && document.visibilityState !== "hidden") {
        last = 0;
        frame = requestAnimationFrame(paint);
      }
    };
    // Not back after the grace time (a GPU process that did not recover): replace every canvas.
    const lost = watchLost(canvases, [railContext, skyContext, ringContext, crowdContext], restored, () =>
      setCanvasGeneration((generation) => Math.min(MAX_REPLACEMENTS, generation + 1)),
    );
    document.addEventListener("visibilitychange", visibility);
    visibility();
    return () => {
      lost.stop();
      unwatch();
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [analyser, microphone, railOn, auroraOn, haloOn, swarmOn, stageElement, canvasGeneration, software]);
  if (!enabled) return null;
  const workspaceAudio = workspaceAudioCapability() === true;
  const sharedWord = workspaceAudio ? "Workspace audio" : "Shared audio";
  const looped = session?.label === "System audio";
  const missing = systemMissing(system);
  const canPromptForSource = (listenable || sharing || systemOffered) && remembered !== "off";
  const listening: Source = session ? (microphone ? "mic" : looped ? "system" : "tab") : "off";
  const listeningTo = microphone ? "the microphone" : looped ? "system audio" : sharedWord.toLowerCase();
  // The selected source stays visible while its capture is active or permission is pending.
  const onSystem = requesting === "system" || (!requesting && listening === "system");
  let status = "Off. Heinzel's own sound still shows.";
  let state: State = "off";
  let triggerLabel = "Audio visualizer";
  let controlWord = "Audio";
  // A choice this device cannot take is not shown at all (design/README.md, Choices): every style needs a canvas, the
  // Halo and the Swarm also the sidebar stage (playful on); a source needs its browser API.
  const offeredStyles = STYLES.filter(
    (style) => drawable && ((style !== "halo" && style !== "swarm") || stageElement !== null),
  );
  // Why the Heinzel styles are missing, if they are: no sidebar stage (the rail), or the Heinzels do not play along.
  const stylesHidden = !drawable ? null : stage === null ? "sidebar" : stage.playful ? null : "playful";
  const nothingShown = !offeredStyles.some((style) => settings.styles[style]);
  if (!settings.master) {
    status = "Audio visualisation is off.";
    controlWord = "Off";
  } else if (requesting) {
    const requested =
      requesting === "mic" ? "microphone" : requesting === "system" ? "system audio" : sharedWord.toLowerCase();
    status = session
      ? `Listening to ${listeningTo}; waiting for ${requested}.`
      : requesting === "system"
        ? "Waiting for permission to use system audio."
        : `Waiting for the browser to allow ${requested}.`;
    triggerLabel = "Audio request";
    controlWord = "Wait";
  } else if (session) {
    status = nothingShown
      ? `Listening to ${listeningTo}. All styles are off.`
      : hasSignal
        ? `Visualizing ${listeningTo}`
        : `Listening to ${listeningTo}. Waiting for sound.`;
    state = hasSignal ? "ok" : "warn";
    triggerLabel = "Audio sharing active";
    controlWord = "On";
  } else if (nothingShown) {
    status = "Nothing shown: every style is off.";
    controlWord = "Off";
  } else if (ownAnalyser) {
    status = hasSignal
      ? `Visualizing ${own.mode === "analysed" ? own.label : "Heinzel's sound"}`
      : "Heinzel's sound is playing quietly.";
    state = hasSignal ? "ok" : "warn";
    triggerLabel = "Audio sharing active";
    controlWord = "On";
  } else if (framed) {
    const picks = [listenable && "Microphone", sharing && sharedWord, systemOffered && "System audio"]
      .filter(Boolean)
      .join(" or ");
    status = picks
      ? `Off. Music in a player frame shows once you pick ${picks}.`
      : "Music in a player frame cannot be seen in this browser; Heinzel's own sound still shows.";
    state = "warn";
    controlWord = "Share";
  }
  if (problem && settings.master) {
    status = session ? `${problem} Still listening to ${listeningTo}.` : problem;
    state = "bad";
    triggerLabel = "Audio sharing problem";
    controlWord = "Retry";
  }
  const styleToggles = (
    [
      { style: "spectrum", label: "Spectrum", icon: BarChart3 },
      { style: "aurora", label: "Aurora", icon: Sparkles },
      { style: "halo", label: "Halo", icon: CircleDot },
      { style: "swarm", label: "Swarm", icon: Users },
    ] satisfies { style: VizStyle; label: string; icon: typeof BarChart3 }[]
  ).filter(({ style }) => offeredStyles.includes(style));
  const sourceSegments: Segment<Source>[] = [
    { value: "off", label: "Off", icon: MicOff },
    ...(listenable ? [{ value: "mic" as const, label: "Microphone", icon: Mic }] : []),
    ...(sharing ? [{ value: "tab" as const, label: sharedWord, icon: MonitorSpeaker }] : []),
    ...(systemOffered ? [{ value: "system" as const, label: "System audio", icon: Speaker }] : []),
  ];
  const mark = { ok: "text-ok", warn: "text-warn", bad: "text-bad", off: "text-muted-foreground" }[state] ?? "";
  return (
    <div ref={rootElement} className="flex h-full min-h-0 flex-col items-center text-muted-foreground">
      <FooterItem
        label="Audio visualizer"
        paneName="Audio visualizer controls"
        triggerLabel={triggerLabel}
        state={state}
        content={
          <>
            <AudioLines aria-hidden className="size-5" />
            {!compact && <span className="text-[10px]">{controlWord}</span>}
          </>
        }
        className={`${compact ? "size-11 rounded-full" : "h-12 min-w-11 flex-col gap-0.5 px-1"} ${
          state === "bad" ? "text-bad" : settings.master ? "text-foreground" : "text-muted-foreground"
        }`}
        popoverClassName="w-80 max-w-[calc(100vw-1rem)] p-3"
        actions={
          settings.master && stylesHidden === "sidebar" ? (
            <PaneAction icon={PanelLeftOpen} leaves onClick={() => requestMenuAction("sidebar")}>
              Open sidebar
            </PaneAction>
          ) : settings.master && stylesHidden === "playful" ? (
            <PaneAction icon={Settings2} to={playfulTarget()}>
              Turn on the Heinzels
            </PaneAction>
          ) : undefined
        }
      >
        <div className="space-y-3 px-1.5 pt-2 pb-1">
          {settings.master && (
            <>
              {/* Independent styles, any of them on (design/README.md, Choices): native checkboxes as chips, 2-up, no
                  shared track, so they read as pick-any beside the pick-one source below. */}
              {styleToggles.length > 0 && (
                <fieldset className="m-0 min-w-0 border-0 p-0">
                  <legend className="mb-1 text-xs text-muted-foreground">Show</legend>
                  <div className="grid grid-cols-2 gap-2">
                    {styleToggles.map(({ style, label, icon: Icon }) => {
                      const on = settings.styles[style];
                      return (
                        <label
                          key={style}
                          className={cn(
                            "flex min-h-11 min-w-0 cursor-pointer items-center gap-2 rounded-lg border px-2.5 text-xs",
                            "has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring",
                            on
                              ? "border-transparent bg-primary font-medium text-primary-foreground"
                              : "border-border text-muted-foreground hover:bg-accent hover:text-foreground",
                          )}
                        >
                          <input
                            type="checkbox"
                            className="sr-only"
                            checked={on}
                            onChange={(event) => setStyle(style, event.target.checked)}
                          />
                          <Icon aria-hidden className="size-4 shrink-0" />
                          <span className="min-w-0 flex-1 truncate">{label}</span>
                          <Check aria-hidden className={cn("size-3.5 shrink-0", !on && "invisible")} />
                        </label>
                      );
                    })}
                  </div>
                </fieldset>
              )}
              {/* A hidden choice is never silent (owner 2026-11-14): one line says why, with its one action. */}
              {stylesHidden && (
                <HiddenChoice
                  line={
                    stylesHidden === "sidebar"
                      ? "Halo and Swarm show with the sidebar open."
                      : "Halo and Swarm show while the Heinzels play."
                  }
                />
              )}
              {/* Off is always there; with no source this browser can take, there is nothing to choose. */}
              {sourceSegments.length > 1 && (
                <div className="pt-3">
                  <SegmentedControl
                    legend="Listen to"
                    segments={sourceSegments}
                    value={listening}
                    busy={requesting}
                    allowWhileBusy="off"
                    onSelect={choose}
                  />
                </div>
              )}
              {missing && missing !== notice && <HiddenChoice line={missing} />}
            </>
          )}
          <p className="flex items-start gap-1.5 text-sm">
            <span aria-hidden className={mark}>
              ●
            </span>
            {/* The mark carries the state colour; the words stay foreground, which keeps 4.5:1 on the dark popover
                where color-bad text does not (4.3:1). */}
            <output aria-live="polite" className="break-words text-foreground">
              {status}
            </output>
          </p>
          {notice && settings.master && <p className="text-xs text-foreground">{notice}</p>}
          <p className="text-xs text-muted-foreground">
            {t(
              onSystem || (systemOffered && !listenable && !sharing)
                ? hearsLevelsOnly()
                  ? "audio.visualizerHelpLevels"
                  : "audio.visualizerHelpSystem"
                : sharing && listenable
                  ? "audio.visualizerHelp"
                  : sharing
                    ? "audio.visualizerHelpShared"
                    : listenable
                      ? "audio.visualizerHelpMicrophone"
                      : "audio.visualizerHelpOwn",
            )}
          </p>
          <div className="flex min-h-11 items-center justify-between gap-3 text-sm text-foreground">
            <span id={masterId}>Audio visualisation</span>
            <Switch
              labelledBy={masterId}
              on={settings.master}
              disabled={false}
              onToggle={() => setMaster(!settings.master)}
            />
          </div>
        </div>
      </FooterItem>
      {railOn && analyser ? (
        <canvas
          key={canvasGeneration}
          ref={railCanvas}
          role="img"
          aria-label="Shared audio spectrum"
          className={cn(
            "pointer-events-none min-h-0 w-full",
            compact ? "absolute inset-x-1 bottom-0 h-1.5 w-[calc(100%-0.5rem)]" : "flex-1 px-0.5 pb-1",
          )}
        />
      ) : (
        <div className="min-h-0 flex-1" aria-hidden />
      )}
      {drawing &&
        auroraOn &&
        createPortal(
          <canvas
            key={canvasGeneration}
            ref={auroraCanvas}
            aria-hidden
            data-testid="audio-aurora"
            data-viz-generation={canvasGeneration}
            data-viz-render={software ? "memory" : "default"}
            className="pointer-events-none fixed inset-0 -z-10 size-full"
          />,
          document.body,
        )}
      {stageElement &&
        ((analyser && (haloOn || swarmOn)) || beatSwarm) &&
        createPortal(
          // The stage is the sidebar's free gap (5 to 20 rem high). As a strip the Halo and the Swarm stand side by
          // side; from 12 rem the Halo takes the upper part and the Swarm the floor, each over the full width.
          <div
            aria-hidden
            className="absolute inset-0 flex items-end gap-1 px-2 pb-1 [@container(min-height:12rem)]:flex-col [@container(min-height:12rem)]:items-stretch"
          >
            {haloOn && analyser && (
              <div
                className={cn(
                  "relative h-full min-h-0",
                  swarmOn
                    ? "w-20 shrink-0 [@container(min-height:12rem)]:h-auto [@container(min-height:12rem)]:w-full [@container(min-height:12rem)]:flex-[3]"
                    : "flex-1",
                )}
              >
                <canvas
                  key={canvasGeneration}
                  ref={haloCanvas}
                  data-testid="audio-halo"
                  className="absolute inset-0 size-full"
                />
                <div className="absolute inset-0 flex items-center justify-center">
                  <div ref={haloBust} className="size-9 overflow-hidden rounded-full will-change-transform">
                    <HeinzelAvatar view="bust" {...LISTENER} className="size-full" />
                  </div>
                </div>
              </div>
            )}
            {swarmOn && (
              <div className="relative h-full min-h-0 min-w-0 flex-1 [@container(min-height:12rem)]:h-auto [@container(min-height:12rem)]:flex-[2]">
                <canvas
                  key={canvasGeneration}
                  ref={swarmCanvas}
                  data-testid="audio-swarm"
                  className="absolute inset-0 size-full"
                />
                <div className="absolute inset-0 flex items-end justify-around">
                  {CREW.map((look, index) => (
                    <div
                      key={look.hat}
                      ref={(element) => {
                        swarmFigures.current[index] = element;
                      }}
                      data-swarm-figure
                      className="aspect-[4/7] h-[70%] max-h-36 origin-bottom will-change-transform"
                    >
                      <HeinzelAvatar view="full" {...look} className="size-full" />
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>,
          stageElement,
        )}
      {settings.master && framed && !session && !requesting && canPromptForSource && (
        <SourcePrompt
          onSystem={systemOffered ? () => choose("system") : null}
          onTab={sharing ? () => choose("tab") : null}
          tabLabel={workspaceAudio ? "Use workspace audio" : "Share this tab"}
          tabLast={!workspaceAudio}
          onMic={listenable ? () => choose("mic") : null}
        />
      )}
    </div>
  );
}

/** Why a choice is not offered here: one plain line; its one action, if any, is in the pane's action row. */
function HiddenChoice({ line }: { line: string }) {
  return <p className="text-xs text-muted-foreground">{line}</p>;
}

/** Settings on the one "playful" switch, from the screen the person is on (the app's browser router). */
function playfulTarget(): string {
  const params = new URLSearchParams(window.location.search);
  params.set("settings", "hz");
  params.set("q", "hz.playful");
  return `${window.location.pathname}?${params}${window.location.hash}`;
}

/** The one compact question, once music plays in a frame: browsers require the person's own yes. Sources that need no
 * share prompt come first (h2a): system audio, the desktop's workspace audio, the microphone; a browser tab share,
 * with its sharing bar, comes last. On a phone or a short landscape screen a floating card would cover the player it
 * asks about, so there the question stays in the Audio pane. */
function SourcePrompt({
  onSystem,
  onTab,
  tabLabel,
  tabLast,
  onMic,
}: {
  onSystem: (() => void) | null;
  /** Null where the browser cannot share a tab's audio (every iPhone browser). */
  onTab: (() => void) | null;
  tabLabel: string;
  /** A browser tab share shows the browser's sharing bar, so it is offered after the microphone. */
  tabLast: boolean;
  /** Null when the microphone API is unavailable. */
  onMic: (() => void) | null;
}) {
  const [dismissed, setDismissed] = useState(false);
  if (dismissed) return null;
  const tab = onTab && (
    <Button size="sm" variant="outline" onClick={onTab}>
      {tabLabel}
    </Button>
  );
  return createPortal(
    <aside
      aria-label="Let Heinzel see the music"
      className="fixed right-12 bottom-14 z-(--layer-popover) w-64 max-sm:hidden [@media(max-height:40rem)]:hidden rounded-xl border border-border bg-popover p-3 text-xs text-foreground shadow-lg"
    >
      <p className="mb-2 font-medium">Let Heinzel see the music?</p>
      <div className="flex flex-wrap gap-2">
        {onSystem && (
          <Button size="sm" variant="outline" onClick={onSystem}>
            Use system audio
          </Button>
        )}
        {!tabLast && tab}
        {onMic && (
          <Button size="sm" variant="outline" onClick={onMic}>
            Use microphone
          </Button>
        )}
        {tabLast && tab}
        <Button size="sm" variant="ghost" aria-label="Not now" onClick={() => setDismissed(true)}>
          Not now
        </Button>
      </div>
    </aside>,
    document.body,
  );
}
