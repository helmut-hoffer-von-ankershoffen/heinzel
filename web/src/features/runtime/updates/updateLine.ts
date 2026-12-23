// How closely a window follows what hz knows of updates (ADR 0116). hz says on the open notice stream when that changed
// (`update`), so a window asks at once then, and rarely otherwise. A window that hears nothing from its stream, or never
// did, asks every two seconds as it always has: a 30-second countdown must never pass unseen.
import { useEffect } from "react";

/** While something is under way or was asked for, and wherever hz can't say that something changed. */
export const CLOSE_MS = 2_000;
export const SEEN_MS = 30_000;
export const UNSEEN_MS = 60_000;
/** hz pings every 5 seconds, on a very busy computer within 16: a line silent for longer is dead, browser or not. */
const SILENT_MS = 20_000;
/** How long after a person's click the window follows closely: an installer and a restart fit into it. */
const ASKED_MS = 120_000;
/** A look this long after the one before it is the first after a sleep of the page or the computer. */
const SLEPT_MS = 5_000;

/** When the line was last heard; null while it is down, and until hz said on it that it tells of updates. */
let heardAt: number | null = null;
let askedUntil = 0;
const asks = new Set<() => void>();
const ask = () => {
  for (const one of asks) one();
};

export const updateLine = {
  /** hz says that the facts changed. A new stream says so first, which also proves that this hz tells at all. */
  told(): void {
    heardAt = Date.now();
    ask();
  },
  /** Anything came, a ping too. */
  heard(): void {
    if (heardAt !== null) heardAt = Date.now();
  },
  /** The line broke. hz may be restarting: ask now, and closely until a line is up again. */
  lost(): void {
    const was = heardAt !== null;
    heardAt = null;
    if (was) ask();
  },
  /** A person asked for an update, a restart or a look: follow it closely for a while. */
  hurry(): void {
    askedUntil = Date.now() + ASKED_MS;
    ask();
  },
  /** Whether nothing came on a line that is up for longer than hz ever is silent, or the clock was set back. */
  silent(): boolean {
    const now = Date.now();
    return heardAt !== null && (now - heardAt > SILENT_MS || heardAt > now);
  },
  /** The time until the next question; `underWay` says that the last answer needs following. */
  pace(underWay: boolean): number {
    if (underWay || heardAt === null || updateLine.silent() || Date.now() < askedUntil) return CLOSE_MS;
    return document.visibilityState === "visible" ? SEEN_MS : UNSEEN_MS;
  },
};

/** Ask with `refetch` whenever hz says that something changed, and when this window comes back. */
export function useUpdateLine(refetch: () => unknown): void {
  useEffect(() => {
    const again = () => void refetch();
    asks.add(again);
    return () => {
      asks.delete(again);
    };
  }, [refetch]);
}

/**
 * Ask at once when the window comes into view, when the page or the computer wakes, and when the line falls silent: the
 * next question may be a minute away then, and a countdown has thirty seconds. Once for each window.
 */
export function useAskOnReturn(): void {
  useEffect(() => {
    let looked = Date.now();
    let silent = updateLine.silent();
    const look = () => {
      const now = Date.now();
      const slept = now - looked > SLEPT_MS || now < looked;
      looked = now;
      const fellSilent = !silent && updateLine.silent();
      silent = updateLine.silent();
      if (slept || fellSilent) ask();
    };
    const seen = () => {
      looked = Date.now();
      if (document.visibilityState === "visible") ask();
    };
    const timer = window.setInterval(look, 1_000);
    document.addEventListener("visibilitychange", seen);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", seen);
    };
  }, []);
}
