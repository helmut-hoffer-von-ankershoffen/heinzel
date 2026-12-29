// "Suggest a change" from the first press to the notice: which step is on screen, and the draft. It lives here, not in
// a component, so closing the sheet, turning a phone or a reload loses nothing that was written. The picker and the
// sheet load when this first leaves `off`; until then nothing listens and nothing is drawn.
import { useSyncExternalStore } from "react";
import type { components } from "@/api/schema";
import { POINT_DRAFT, writingStopped } from "@/lib/keptDrafts";
import type { Mark } from "./marks";
import type { Sort } from "./names";

export type Kind = "wish" | "bug";
export type Place = { page: string; element: string; sort: Sort; window: string; theme: "dark" | "light" };
/** A picture as it was taken: a data URL, and its size on the page in CSS pixels. */
export type Picture = { url: string; width: number; height: number };
export type Draft = {
  text: string;
  kind: Kind;
  place: Place;
  /** `lost`: it was there before the page was loaded again; `failed`: it could not be taken. */
  picture: Picture | "taking" | "failed" | "lost";
  /** The person left the picture out. */
  bare: boolean;
  marks: Mark[];
  /** It was sent and no answer came, or none yet: a second Send could file it twice. Kept over a reload. */
  unanswered: boolean;
};
export type Sent = components["schemas"]["Suggested"];
/** Whether a suggestion can be sent, and where the page says it goes. */
export type Goes = components["schemas"]["Readiness"];
export type Point = {
  /** `ask`: who gets the suggestions, before the first one. */
  stage: "off" | "ask" | "pick" | "write";
  draft: Draft | null;
  sending: boolean;
  error: string | null;
  sent: Sent | null;
};

/** A kept picture longer than this would fill the tab's storage; the words alone are kept then. */
const KEPT_PICTURE = 1_500_000;

/** The draft of this tab, if one was left behind by a reload. */
function kept(): Draft | null {
  try {
    const draft = JSON.parse(sessionStorage.getItem(POINT_DRAFT) ?? "null") as Draft | null;
    return draft && typeof draft.text === "string" && Array.isArray(draft.marks) ? draft : null;
  } catch {
    return null;
  }
}

function keep(draft: Draft | null): void {
  try {
    if (!draft || writingStopped()) sessionStorage.removeItem(POINT_DRAFT);
    else {
      const light = typeof draft.picture === "object" && draft.picture.url.length <= KEPT_PICTURE;
      sessionStorage.setItem(
        POINT_DRAFT,
        JSON.stringify(light || draft.picture === "failed" ? draft : { ...draft, picture: "lost", marks: [] }),
      );
    }
  } catch {
    // No storage, or a full one: the draft lives as long as the page.
  }
}

const OFF: Point = { stage: "off", draft: null, sending: false, error: null, sent: null };
let current: Point | null = null;
const listeners = new Set<() => void>();

function begin(): Point {
  const draft = kept();
  // The page was loaded again while a suggestion was on its way: the sheet is back and says so.
  return { ...OFF, draft, stage: draft?.unanswered ? "write" : "off" };
}
export const point = (): Point => {
  current ??= begin();
  return current;
};

export function setPoint(change: Partial<Point>): void {
  const before = point();
  current = { ...before, ...change };
  if (current.draft !== before.draft) keep(current.draft);
  for (const listener of listeners) listener();
}

export const changeDraft = (change: Partial<Draft>): void => {
  const { draft } = point();
  if (draft) setPoint({ draft: { ...draft, ...change } });
};

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
export const usePoint = (): Point => useSyncExternalStore(subscribe, point);

let offered = false;
/** Whether a tracker takes suggestions; until one does, the start asks which. */
let taken = false;
/** Whether pointing can start here now: said by its one host in the shell, asked by the pages of plugins. */
export const pointOffered = (): boolean => offered;
export const usePointOffered = (): boolean => useSyncExternalStore(subscribe, pointOffered);
export function offerPointing(now: boolean, ready = now): void {
  taken = ready;
  if (offered === now) return;
  offered = now;
  for (const listener of listeners) listener();
}

/** Whether something is written that a new start would lose. */
const written = (draft: Draft | null): boolean => !!draft && (draft.text.trim() !== "" || draft.marks.length > 0);

/** Begin: the picker, or the sheet with what was written before and never sent; first of all who gets it. */
export function startPointing(): void {
  const { stage, sending } = point();
  if (stage !== "off" || sending) return;
  if (taken) goOnPointing();
  else setPoint({ stage: "ask", sent: null });
}
/** From the start, or from the question who gets it once that is answered. */
export function goOnPointing(): void {
  setPoint({ stage: written(point().draft) ? "write" : "pick", sent: null });
}

/** For tests: what loading the page again does. */
export function reloadPoint(): void {
  current = null;
  for (const listener of listeners) listener();
}

/** For tests: forget everything. */
export function resetPoint(): void {
  current = { ...OFF };
  keep(null);
  for (const listener of listeners) listener();
}
