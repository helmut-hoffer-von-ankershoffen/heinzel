import { useEffect, useRef, useState } from "react";
import { type DesktopUse, followDesktopUse, noticeTyping, pageInUse } from "./appUse";
import { watchArrivals } from "./arrival";
import type { UpdateStatus } from "./controller";
import { reloadHeld, workOnScreen } from "./work";

const KEY = "hz.update.desktopCountdown";
const COUNTDOWN_MS = 30_000;
/** A restart the server refused (a chat had just begun) is tried again after this; a cancelled one never is. */
const RETRY_MS = 10 * 60_000;
/** `deadline` null: no countdown any more, the button only; from `retry` on, a countdown may open again. */
type Decision = { target: string; deadline: number | null; retry?: number; unanswered?: number };
/** How often a countdown starts over for a window that only came into view; someone who acts there gets it every time. */
const UNANSWERED = 3;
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
    if (saved?.deadline === null && saved.retry && saved.retry <= Date.now()) return null;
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

/** One countdown per app/backend pair, shared by same-origin windows and preserved across frontend reloads. */
export function useDesktopCountdown(target: string | null, enabled: boolean, idle: boolean, restart: () => void) {
  const [seconds, setSeconds] = useState<number | null>(null);
  const [manual, setManual] = useState(false);
  const desktopUse = useRef<() => DesktopUse>(() => "unknown");
  const askDesktop = useRef(false);
  const arrivals = useRef<ReturnType<typeof watchArrivals> | null>(null);
  const onMac = localMacClient() !== null;
  useEffect(() => (onMac ? noticeTyping() : undefined), [onMac]);
  useEffect(() => {
    if (!target) return;
    const watch = watchArrivals();
    arrivals.current = watch;
    askDesktop.current = false;
    const desktop = followDesktopUse(() => askDesktop.current);
    desktopUse.current = desktop.use;
    return () => {
      watch.stop();
      desktop.stop();
      desktopUse.current = () => "unknown";
    };
  }, [target]);
  useEffect(() => {
    setSeconds(null);
    setManual(false);
    if (!target) return;
    let active = true;
    const update = () => {
      let decision = read(target);
      const arrival = arrivals.current?.look(Date.now()) ?? "none";
      askDesktop.current = enabled && idle && decision?.deadline !== null && !held();
      setManual(decision?.deadline === null);
      if (!enabled || decision?.deadline === null) {
        if (decision && decision.deadline !== null) store(null);
        setSeconds(null);
        return;
      }
      const now = Date.now();
      const use = desktopUse.current();
      if (!idle || use === "used" || held()) {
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
      const deadline = decision?.deadline ?? now + COUNTDOWN_MS;
      if (!decision) store({ target, deadline });
      const left = Math.max(0, Math.ceil((deadline - now) / 1000));
      if (left) {
        setSeconds(left);
        return;
      }
      const attempt = () => {
        if (!active || read(target)?.deadline !== deadline) return;
        if (desktopUse.current() !== "free" || held()) return;
        store({ target, deadline: null });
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
