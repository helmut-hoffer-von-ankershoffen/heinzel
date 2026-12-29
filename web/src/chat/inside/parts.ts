// What the parts of "Inside NAME" share (ADR 0242): one view with four tabs, small beside the chat or large in the
// page's place. Each tab is one part that gets these few things and reads the rest itself, only while it is open.
import { useSyncExternalStore } from "react";

export type InsideTab = "now" | "done" | "crew" | "customize";
/** The tabs, in this order. */
export const TABS: readonly InsideTab[] = ["now", "done", "crew", "customize"];
/** Beside the chat stand the latest few and the way to all of it. */
export type Size = "beside" | "page";
/** The headings a press outside leads to: what it has in mind, and who it is. */
export type Part = "mind" | "who";

export type PartProps = {
  sessionId: string;
  name: string;
  size: Size;
  /** Id of the newest message, "" before the first: it belongs into the key of what an answer can change. */
  newest: string;
  /** Its chat is over: what was is shown, and nothing starts or changes anything. */
  retired: boolean;
  /** Wraps a press that leads elsewhere: where the view covers the chat it makes room first. */
  leave: (go: () => void) => () => void;
  /** Makes the view large; null where it is large already or can't be. */
  toAll: (() => void) | null;
};

/** The name of the open tab in the large view's address. */
export const PARAM = "inside";
/** The name of what is opened in "Customize": a job, an entry of its own schedule, or one of the lines there. */
export const OPEN = "open";
/** The lines of "Customize" that an address can open. */
export const LINES = ["ai", "use", "cost", "skills", "alerts", "goes-by"] as const;
export type LineName = (typeof LINES)[number];

/** Review links that lead to the older records at the end of "Done". */
export const REVIEWS = ["contract-chat", "schedule-chat", "notification-chat", "connected-chat"] as const;

export const isTab = (value: string | null): value is InsideTab => TABS.some((tab) => tab === value);

/** The tab an address opens: what is to be opened names it before anything else does. */
export function tabIn(params: URLSearchParams): InsideTab {
  if (params.has(OPEN)) return "customize";
  if (REVIEWS.some((key) => params.has(key))) return "done";
  const named = params.get(PARAM);
  return isTab(named) ? named : "customize";
}

/** The address of one tab of a Heinzel's large view. */
export const insidePath = (sessionId: string, tab: InsideTab): string => `/heinzel/${sessionId}?${PARAM}=${tab}`;
/** The address of one thing in "Customize": a job, or one of its lines. */
export const openPath = (sessionId: string, what: string): string =>
  `/heinzel/${sessionId}?${OPEN}=${encodeURIComponent(what)}`;

const OWN: readonly string[] = [PARAM, OPEN, ...REVIEWS];
/** The same address at another part of the view: what else stands in it, such as the chat and its review, stays. */
export function atPart(now: URLSearchParams, part: Iterable<[string, string]>): URLSearchParams {
  const next = new URLSearchParams(now);
  for (const key of OWN) next.delete(key);
  for (const [key, value] of part) next.set(key, value);
  return next;
}
/** Where a link leads that is about a part of this Heinzel's view and nothing else, such as its settings; else null. */
export function partOf(href: string, sessionId: string): URLSearchParams | null {
  const url = URL.canParse(href, window.location.href) ? new URL(href, window.location.href) : null;
  if (url?.origin !== window.location.origin || url.hash || largeIn(url.pathname) !== sessionId) return null;
  return [...url.searchParams.keys()].every((key) => OWN.includes(key)) ? url.searchParams : null;
}

/**
 * What a step says that goes on in what one looks at already: no landing, so the focus stays. The browser keeps it with
 * the step also when the app is loaded anew there; then one does land, so it holds for the page that said it alone.
 */
const HERE = performance.timeOrigin;
export const QUIETLY = { quiet: HERE };
export const isQuiet = (state: unknown): boolean => (state as { quiet?: number } | null)?.quiet === HERE;

/** On to the large view of the next Heinzel, without a word about where one lands: the chat stays in front. */
export const goesOn = (state: unknown = null) => ({
  ...(typeof state === "object" ? state : null),
  ...QUIETLY,
  front: "chat",
});

/** The Heinzel whose large view an address is. */
export const largeIn = (pathname: string): string | null => /^\/heinzel\/(hz-[^/]+)$/.exec(pathname)?.[1] ?? null;

// The small view has no address: its open tab is this window's alone, and the same one for every Heinzel. The large
// view says here which one it shows, so that it goes on small where it was.
type Beside = { tab: InsideTab; row: string | null };
let beside: Beside = { tab: "now", row: null };
/** A part that a press asked for, until its heading is there and took the focus. */
let wanted: Part | null = null;
const listeners = new Set<() => void>();
const changed = () => {
  for (const listener of listeners) listener();
};
export function openBeside(tab: InsideTab, part: Part | null = null, row: string | null = null): void {
  wanted = part;
  beside = { tab, row };
  changed();
}
/** Ask for a part of the tab that is open or about to be. */
export function askFor(part: Part | null): void {
  wanted = part;
  changed();
}
export const partAsked = (): Part | null => wanted;

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
export const useBeside = (): InsideTab => useSyncExternalStore(subscribe, () => beside.tab);
export const useBesideRow = (): string | null => useSyncExternalStore(subscribe, () => beside.row);
export const useAsked = (): Part | null => useSyncExternalStore(subscribe, () => wanted);
/** The large view shows this now: small, it goes on there. */
export function syncBeside(tab: InsideTab, row: string | null): void {
  if (beside.tab === tab && beside.row === row) return;
  beside = { tab, row };
  changed();
}
