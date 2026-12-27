// What the parts of "Look inside" share (ADR 0242): the panel beside a chat and the Heinzel's own page show the same
// three tabs, and each tab is one part that gets these few things and reads the rest itself, only while it is open.
import { useSyncExternalStore } from "react";

export type InsideTab = "now" | "done" | "crew";
/** The tabs that are there, in this order; one alone draws no row. */
export const TABS: readonly InsideTab[] = ["now", "done", "crew"];
/** Beside the chat stands what is now and the latest few; on its page all of it. */
export type Size = "beside" | "page";

export type PartProps = {
  sessionId: string;
  name: string;
  size: Size;
  /** Id of the newest message, "" before the first: it belongs into the key of what an answer can change. */
  newest: string;
  /** Its chat is over: what was is shown, and nothing starts or changes anything. */
  retired: boolean;
  /** Wraps a press that leads elsewhere: where the panel covers the chat it makes room first. */
  leave: (go: () => void) => () => void;
  /** Beside the chat: the same tab on its page, with all of it. Null on the page. */
  toAll: (() => void) | null;
};

/** The name of the open tab in the page's address. */
export const PARAM = "inside";

export const isTab = (value: string | null): value is InsideTab =>
  value === "now" || value === "done" || value === "crew";

/** The address of one tab on a Heinzel's page. */
export const insidePath = (sessionId: string, tab: InsideTab): string => `/heinzel/${sessionId}?${PARAM}=${tab}`;

// Beside the chat the open tab is this window's alone: page and panel may stand side by side.
let beside: InsideTab = "now";
const listeners = new Set<() => void>();
export function openBeside(tab: InsideTab): void {
  beside = tab;
  for (const listener of listeners) listener();
}
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
export const useBeside = (): InsideTab => useSyncExternalStore(subscribe, () => beside);
