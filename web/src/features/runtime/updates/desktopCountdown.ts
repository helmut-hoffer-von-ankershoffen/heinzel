import { useEffect, useRef, useState } from "react";
import { type DesktopUse, followDesktopUse, noticeTyping, pageInUse, pageUse } from "./appUse";
import { noticeHiding, seenAgain, unseenFor, watchArrivals } from "./arrival";
import type { UpdateStatus } from "./controller";
import { reloadHeld, workOnScreen } from "./work";

const KEY = "hz.update.desktopCountdown";
const COUNTDOWN_MS = 30_000;
/** A restart the server refused (a chat had just begun) is tried again after this; a cancelled one never is. */
const RETRY_MS = 10 * 60_000;
/**
 * `deadline` null: no countdown any more, the button only; from `retry` on, a countdown may open again. `tried`: the
 * countdown ended and the page asked for the restart itself, nobody cancelled it.
 */
type Decision = { target: string; deadline: number | null; retry?: number; tried?: boolean; unanswered?: number };
/** How often a countdown starts over for a window that only came into view; someone who acts there gets it every time. */
const UNANSWERED = 3;
/** A look this long after the one before is the first after a sleep of the page. */
const AWAKE_MS = 5_000;
type DesktopClient = { clientFlavor?: string; clientOS?: string; remoteWorkspace?: boolean; lifecycle?: unknown };
let inThisWindow: Decision | null = null;
let localOnly = false;

export function localMacClient(): string | null {
  const bridge = (window as Window & { heinzelDesktop?: DesktopClient }).heinzelDesktop;
  const local = ["127.0.0.1", "localhost", "[::1]"].includes(window.location.hostname);
  if (!local || !bridge || bridge.remoteWorkspace) return null;
  // The Electron bundle being replaced may predate clientOS.
  if (bridge.clientFlavor === "electron") return /^Mac/.test(navigator.platform) ? "electron" : null;
  // Older native Mac bundles expose lifecycle on their local workspace. Their iOS counterparts do not.
  const nativeMac =
    bridge.clientOS === "macOS" || (bridge.clientOS === undefined && typeof bridge.lifecycle === "function");
  return bridge.clientFlavor === "native" && nativeMac ? "native" : null;
}

/** Whether this page is in the native Mac app, whichever computer's workspace it is. */
function inNativeMacApp(): boolean {
  const bridge = (window as Window & { heinzelDesktop?: DesktopClient }).heinzelDesktop;
  return bridge?.clientFlavor === "native" && bridge.clientOS === "macOS";
}

export function desktopRestartTarget(status: UpdateStatus | undefined): string | null {
  if (!status) return null;
  const desktop = status.desktop;
  if (!desktop?.behind || desktop.held || !desktop.version || desktop.variant !== localMacClient()) return null;
  // One countdown per attempt the server counts: after a failed install it holds the next one, for hours and at last
  // for good, so the app never restarts again and again for a release it can't take.
  const again = desktop.failures ? `:${desktop.failures}` : "";
  return desktop.variant ? `${desktop.variant}:${desktop.version}:${status.current}${again}` : null;
}

function read(target: string): Decision | null {
  try {
    const saved = localOnly ? inThisWindow : (JSON.parse(localStorage.getItem(KEY) ?? "null") as Decision | null);
    // Further ahead than either can be: a clock that was ahead wrote it, and waiting for that time could take a year.
    if (saved?.deadline && saved.deadline - Date.now() > COUNTDOWN_MS) return null;
    const retryIn = saved?.retry ? saved.retry - Date.now() : null;
    if (saved?.deadline === null && retryIn !== null && (retryIn <= 0 || retryIn > RETRY_MS)) return null;
    return saved?.target === target && (saved.deadline === null || Number.isFinite(saved.deadline)) ? saved : null;
  } catch {
    return inThisWindow?.target === target ? inThisWindow : null;
  }
}

function store(decision: Decision | null): void {
  inThisWindow = decision;
  try {
    if (decision) localStorage.setItem(KEY, JSON.stringify(decision));
    else localStorage.removeItem(KEY);
    localOnly = false;
  } catch {
    localOnly = true;
  }
}

/** The server refused the automatic restart: nothing was changed, so offer it again later. */
export function restartRefused(target: string): void {
  if (read(target)?.deadline === null) store({ target, deadline: null, retry: Date.now() + RETRY_MS });
}

const held = (): boolean => reloadHeld() || workOnScreen() || pageInUse();

/** What the desktop said about its own surfaces at the last look. */
let desktopSaid: DesktopUse = "unknown";
/** Someone cancelled the restart for this version. */
let cancelled = false;

/** What of a page is in use, in one word; "free" when nothing is. */
type PageWord = "free" | "typing" | "sound" | "text" | "draft" | "dialog";
export type AppWord = PageWord | "unknown" | "cancelled" | "desktop";

const pageWord = (): PageWord =>
  pageUse() ?? (workOnScreen() ? "dialog" : null) ?? (reloadHeld() ? "draft" : null) ?? "free";

/**
 * The Mac app's question to the page in its window: what of it is in use? The app asks it before it restarts itself for
 * an update while the window shows another computer. The page answers on the question itself, in the same moment, and
 * can do nothing else with it: whether the app is old, and whether it restarts, only the app's own computer knows.
 */
const USE_QUESTION = "hz:app-use";

function answerAppUse(event: Event): void {
  const asked = (event as CustomEvent<{ use?: PageWord } | null>).detail;
  if (asked) asked.use = pageWord();
}

/**
 * What of the app is in use, in one word for hz's log: why the app stays on its old version. "free" only on a fresh
 * answer of the desktop. Only the page of this Mac's own app knows; null in every other window.
 */
export function appWord(): AppWord | null {
  if (localMacClient() === null) return null;
  if (cancelled) return "cancelled";
  const used = pageWord();
  return used !== "free" ? used : desktopSaid === "used" ? "desktop" : desktopSaid;
}

/** One countdown per app/backend pair, shared by same-origin windows and preserved across frontend reloads. */
export function useDesktopCountdown(target: string | null, enabled: boolean, idle: boolean, restart: () => void) {
  const [seconds, setSeconds] = useState<number | null>(null);
  const [manual, setManual] = useState(false);
  const desktopUse = useRef<() => DesktopUse>(() => "unknown");
  const lookAtDesktop = useRef(() => {});
  const askDesktop = useRef(false);
  const arrivals = useRef<ReturnType<typeof watchArrivals> | null>(null);
  const asked = inNativeMacApp();
  const noticed = asked || localMacClient() !== null;
  useEffect(() => (noticed ? noticeTyping() : undefined), [noticed]);
  useEffect(() => {
    if (!asked) return;
    window.addEventListener(USE_QUESTION, answerAppUse);
    return () => window.removeEventListener(USE_QUESTION, answerAppUse);
  }, [asked]);
  useEffect(() => noticeHiding(), []);
  useEffect(() => {
    if (!target) return;
    const watch = watchArrivals();
    arrivals.current = watch;
    askDesktop.current = false;
    const desktop = followDesktopUse(() => askDesktop.current);
    desktopUse.current = desktop.use;
    lookAtDesktop.current = desktop.look;
    return () => {
      watch.stop();
      desktop.stop();
      desktopUse.current = () => "unknown";
      lookAtDesktop.current = () => {};
      desktopSaid = "unknown";
      cancelled = false;
    };
  }, [target]);
  useEffect(() => {
    setSeconds(null);
    setManual(false);
    if (!target) return;
    let active = true;
    let looked = 0;
    const update = () => {
      let decision = read(target);
      const arrival = arrivals.current?.look(Date.now()) ?? "none";
      askDesktop.current = enabled && idle && decision?.deadline !== null && !held();
      lookAtDesktop.current();
      setManual(decision?.deadline === null);
      cancelled = decision?.deadline === null && !decision.retry && !decision.tried;
      if (!enabled || decision?.deadline === null) {
        if (decision && decision.deadline !== null) store(null);
        setSeconds(null);
        return;
      }
      const now = Date.now();
      const justWoke = now - looked > AWAKE_MS;
      looked = now;
      if (arrival !== "none") seenAgain(now);
      const use = desktopUse.current();
      desktopSaid = use;
      if (!idle || use === "used" || held()) {
        seenAgain(now); // whoever paused the music or waits for the answer may be right here: 30 seconds from its end
        if (decision) store(null);
        setSeconds(null);
        return;
      }
      // Someone came back while it counted, perhaps unseen: it starts over in front of them. A window that comes into
      // view again and again without anyone acting ends it at last, so the app always follows.
      const unanswered = arrival === "acted" ? 0 : (decision?.unanswered ?? 0) + 1;
      if (decision && arrival !== "none" && unanswered <= UNANSWERED) {
        decision = { target, deadline: now + COUNTDOWN_MS, unanswered };
        store(decision);
      }
      // Not known: no countdown begins and none ends, but one under way stays. After every sleep of the page the
      // desktop answers first; dropping the countdown instead would never let a page that sleeps most of the time end it.
      if (use === "unknown" && (!decision || (decision.deadline ?? now) <= now)) {
        setSeconds(null);
        return;
      }
      // Behind a locked screen the page wakes for seconds, minutes apart: a countdown nobody can see would only cost
      // another wake. The time it was hidden already counts as the countdown. The first look only lets the page hear
      // why it woke: someone may just have unlocked the screen.
      const unseen = !decision && unseenFor(COUNTDOWN_MS, now);
      if (unseen && justWoke) {
        setSeconds(null);
        return;
      }
      const deadline = decision?.deadline ?? (unseen ? now : now + COUNTDOWN_MS);
      if (!decision) store({ target, deadline });
      const left = Math.max(0, Math.ceil((deadline - now) / 1000));
      if (left) {
        setSeconds(left);
        return;
      }
      const attempt = () => {
        if (!active || read(target)?.deadline !== deadline) return;
        if (desktopUse.current() !== "free" || held()) return;
        store({ target, deadline: null, tried: true });
        setSeconds(null);
        setManual(true);
        restart();
      };
      if (navigator.locks) void navigator.locks.request(KEY, { ifAvailable: true }, (lock) => lock && attempt());
      else attempt();
    };
    update();
    const timer = window.setInterval(update, 250);
    document.addEventListener("visibilitychange", update);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [enabled, idle, restart, target]);
  return {
    seconds,
    manual,
    cancel: () => {
      if (!target) return;
      store({ target, deadline: null });
      setSeconds(null);
      setManual(true);
    },
  };
}
