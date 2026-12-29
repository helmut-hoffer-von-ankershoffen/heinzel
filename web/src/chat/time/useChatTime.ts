// Where in time somebody reads a chat, and how they get to another place: the days and sections hz knows of the whole
// talk, the place in sight, the jump to one that is not loaded yet, and the way back to where they came from.
// What changes while one scrolls stands in a small store beside React, so that no scroll draws the conversation anew.
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "@/api/client";
import { keys } from "@/api/keys";
import { useThere } from "@/api/there";
import type { DurableChat } from "@/chat/DurableSession";
import type { Place } from "@/chat/pages";
import { result } from "@/chat/sessionQuery";
import { motionAllowed } from "@/components/useIdleLife";
import { dayOf } from "@/lib/dayTime";
import { ownZone } from "@/lib/ownZone";
import { type Axis, axisOf, lastUpTo, sectionAt } from "./axis";

/** The line a message comes to stand at, below the date, with room for the heading of its day. */
export const LINE = 76;
/** So near to an end of what is loaded, the next part is read. */
const AHEAD = 800;
/** So long after the last movement the grip stays. */
const STAYS_MS = 1000;
/** Jumps that follow each other so fast are one: the way back leads to before the first. */
const ONE_MOVE_MS = 8000;
/** The talk is on the screen before its times are asked for. */
/** While a small model names the sections, the headings are looked for this often. */
const NAMED_MS = 15_000;
const LATER_MS = 250;

export type Spot = {
  /** The number of the message at the reading line. */
  place: number;
  /** The end of the talk is in sight. */
  atEnd: boolean;
  /** Somebody scrolls, or did a moment ago. */
  moves: boolean;
  /** There is a way back to where they came from. */
  back: boolean;
};
/** Behind every message: where one reads before anything was looked at, and in a chat without words. */
const END = Number.MAX_SAFE_INTEGER;
const RESTS: Spot = { place: END, atEnd: true, moves: false, back: false };

/** What is read, for whoever shows it; it tells of changes only. */
export class SpotStore {
  #now = RESTS;
  readonly #listeners = new Set<() => void>();
  readonly now = () => this.#now;
  readonly subscribe = (listener: () => void) => {
    this.#listeners.add(listener);
    return () => void this.#listeners.delete(listener);
  };
  set(change: Partial<Spot>): void {
    const next = { ...this.#now, ...change };
    if ((Object.keys(next) as (keyof Spot)[]).every((key) => next[key] === this.#now[key])) return;
    this.#now = next;
    for (const listener of this.#listeners) listener();
  }
}

type Row = { seq: number; top: number };
/** Where somebody was: the message at the line and how far it had gone past it; null is the end. */
type Was = { place: number; past: number } | null;

const seqOf = (row: Element) => Number(row.id.slice("message-".length));
const inField = (node: Element | null) =>
  node instanceof HTMLElement && node.matches("input, textarea, select, [contenteditable]");

type Chat = Pick<DurableChat, "list" | "newest" | "newestKey" | "pages" | "query" | "sessionId" | "showEnd" | "zone">;

export type ChatTime = ReturnType<typeof useChatTime>;

export function useChatTime(chat: Chat) {
  const { list, newest, newestKey, pages, query, sessionId, showEnd } = chat;
  const zone = chat.zone ?? ownZone();
  const said = pages.messages.length > 0;
  /** Of a chat on another computer hz tells no times here (ADR 0243). */
  const elsewhere = useThere(sessionId) !== undefined;
  const [settled, setSettled] = useState(false);
  useEffect(() => {
    if (!said) return;
    const timer = window.setTimeout(() => setSettled(true), LATER_MS);
    return () => window.clearTimeout(timer);
  }, [said]);
  const read = useQuery({
    queryKey: keys.heinzel.chatTimes(sessionId, zone, newestKey),
    queryFn: () => result(api.GET("/heinzel/chat-times", { params: { query: { session_id: sessionId, zone } } })),
    enabled: settled && query.data !== undefined && !elsewhere,
    placeholderData: (previous) => (previous?.session_id === sessionId ? previous : undefined),
    refetchInterval: ({ state }) => (state.data?.naming ? NAMED_MS : false),
    // An hz from before knows no such question: the chat is as it was.
    retry: false,
    gcTime: 60_000,
  });
  const times = read.data;
  const axis: Axis = useMemo(() => axisOf(times?.sections ?? []), [times]);
  const [spot] = useState(() => new SpotStore());

  const live = useRef({ pages, axis, showEnd });
  live.current = { pages, axis, showEnd };

  // The rows and where they stand in the list, measured only when somebody needs them and the list has changed.
  const rows = useRef<Element[] | null>(null);
  const tops = useRef<Row[] | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: other messages are other rows
  useLayoutEffect(() => {
    rows.current = null;
    tops.current = null;
  }, [pages.messages]);
  const rowsNow = useCallback(() => {
    rows.current ??= [...(list.current?.querySelectorAll('[id^="message-"]') ?? [])];
    return rows.current;
  }, [list]);

  const spotNow = useCallback(() => {
    const box = list.current;
    if (!box || box.clientHeight === 0) return;
    const all = rowsNow();
    const edge = box.getBoundingClientRect();
    const index = lastUpTo(all.length, (at) => all[at]?.getBoundingClientRect().top ?? 0, edge.top + LINE + 1);
    const row = all[index];
    const end = newest.current?.getBoundingClientRect().top ?? 0;
    spot.set({
      place: row ? seqOf(row) : END,
      atEnd: live.current.pages.atEnd && end < edge.bottom + edge.height / 2,
    });
  }, [list, newest, rowsNow, spot]);

  // One look for each frame in which something moved, however many scrolls the browser tells of.
  useEffect(() => {
    const box = list.current;
    if (!box) return;
    let frame = 0;
    let before = box.scrollTop;
    let calm: number | undefined;
    const looked = () => {
      frame = 0;
      const [now, up] = [box.scrollTop, box.scrollTop < before];
      const down = now > before;
      before = now;
      spotNow();
      const { pages: shown } = live.current;
      if (shown.again) return;
      if (up && now < AHEAD) shown.older?.();
      else if (down && box.scrollHeight - now - box.clientHeight < AHEAD) shown.newer?.();
    };
    const scrolled = () => {
      if (!frame) frame = requestAnimationFrame(looked);
      spot.set({ moves: true });
      window.clearTimeout(calm);
      calm = window.setTimeout(() => spot.set({ moves: false }), STAYS_MS);
    };
    box.addEventListener("scroll", scrolled, { passive: true });
    return () => {
      box.removeEventListener("scroll", scrolled);
      cancelAnimationFrame(frame);
      window.clearTimeout(calm);
    };
  }, [list, spot, spotNow]);
  // Other messages, or their times: the same scroll position is another place.
  // biome-ignore lint/correctness/useExhaustiveDependencies: see above
  useEffect(spotNow, [pages.messages, pages.atEnd, times, spotNow]);

  // The way back ----------------------------------------------------------------------------------------------------
  const been = useRef<Was[]>([]);
  const moved = useRef(0);
  const whereNow = useCallback((): Was => {
    const box = list.current;
    if (!box || spot.now().atEnd) return null;
    const row = document.getElementById(`message-${spot.now().place}`);
    return (
      row && { place: spot.now().place, past: box.getBoundingClientRect().top + LINE - row.getBoundingClientRect().top }
    );
  }, [list, spot]);
  const leave = useCallback(() => {
    const now = Date.now();
    if (now - moved.current > ONE_MOVE_MS || !been.current.length)
      been.current = [...been.current.slice(-19), whereNow()];
    moved.current = now;
    spot.set({ back: true });
  }, [spot, whereNow]);

  // The jump --------------------------------------------------------------------------------------------------------
  /** How the page that is on its way is shown once it is there. */
  const landing = useRef<{ past: number; focus: boolean }>({ past: 0, focus: false });
  /** Brings a message to the reading line; how far below it (or above, less than 0) it stays when the list ends. */
  const stand = useCallback(
    (place: number, past: number, focus: boolean) => {
      const box = list.current;
      const all = rowsNow();
      const row = all[lastUpTo(all.length, (at) => (all[at] ? seqOf(all[at]) : 0), place)];
      if (!box || !row) return 0;
      const off = () => row.getBoundingClientRect().top - box.getBoundingClientRect().top - LINE + past;
      box.scrollTop += off();
      if (focus) row.querySelector<HTMLElement>("[data-message-time-row]")?.focus({ preventScroll: true });
      spotNow();
      return box.clientHeight ? off() : 0;
    },
    [list, rowsNow, spotNow],
  );
  /** Whether the message with this number is among those that are loaded, or lies between two of them. */
  const isLoaded = useCallback((place: number) => {
    const { messages } = live.current.pages;
    const [first, last] = [messages[0]?.seq, messages.at(-1)?.seq];
    return first !== undefined && last !== undefined && place >= first && place <= last;
  }, []);
  const go = useCallback(
    (to: Place, { past = 0, focus = false } = {}) => {
      if ("place" in to && isLoaded(to.place)) {
        const off = stand(to.place, past, focus);
        const { hasNewer, hasOlder } = live.current.pages;
        // Near the end of what is loaded it can't come up to the line: then a page of its own is read around it.
        if (!(off > 1 && hasNewer) && !(off < -1 && hasOlder)) return;
      }
      landing.current = { past, focus };
      live.current.pages.open(to);
    },
    [isLoaded, stand],
  );
  const { around, jumped, target } = pages;
  useLayoutEffect(() => {
    if (jumped === undefined || around === undefined || target !== undefined) return;
    rows.current = null;
    stand(around, landing.current.past, landing.current.focus);
    if (motionAllowed())
      list.current?.animate?.([{ opacity: 0.35 }, { opacity: 1 }], { duration: 160, easing: "ease-out" });
  }, [jumped, around, target, stand, list]);

  const goSection = useCallback(
    (index: number, focus = false) => {
      const section = live.current.axis.sections[index];
      if (!section) return;
      leave();
      go({ place: section.place }, { focus });
    },
    [go, leave],
  );
  const toEnd = useCallback(() => {
    been.current = [];
    spot.set({ back: false });
    live.current.showEnd();
  }, [spot]);
  const goBack = useCallback(() => {
    const was = been.current.pop();
    moved.current = 0;
    spot.set({ back: been.current.length > 0 });
    if (was === null) live.current.showEnd();
    else if (was) go({ place: was.place }, { past: was.past });
  }, [go, spot]);

  /** The section somebody reads in now. */
  const sectionNow = useCallback(() => sectionAt(live.current.axis, spot.now().place), [spot]);
  /** One section up or down, or with `day` to the first one of another day. */
  const step = useCallback(
    (by: 1 | -1, day = false) => {
      const { sections } = live.current.axis;
      const here = sectionNow();
      const own = sections[here];
      if (!own) return;
      if (!day) {
        // Up from the middle of a section leads to its beginning first, as in a book.
        const inside = by < 0 && spot.now().place > own.place;
        return here + by >= sections.length ? toEnd() : goSection(inside ? here : Math.max(0, here + by));
      }
      const days = sections.map(({ at }) => dayOf(at, zone));
      let next = here;
      while (days[next] === days[here]) next += by;
      if (days[next] === undefined) return by > 0 ? toEnd() : goSection(0);
      while (by < 0 && days[next - 1] === days[next]) next--;
      goSection(next);
    },
    [goSection, sectionNow, spot, toEnd, zone],
  );

  // Dragging ----------------------------------------------------------------------------------------------------------
  /** The talk follows to `place`, which may lie between two messages; false when that part is not loaded. */
  const follow = useCallback(
    (place: number, towards: 1 | -1) => {
      const box = list.current;
      if (!box || !isLoaded(place)) return false;
      if (!tops.current) {
        const edge = box.getBoundingClientRect().top - box.scrollTop;
        tops.current = rowsNow().map((row) => ({ seq: seqOf(row), top: row.getBoundingClientRect().top - edge }));
      }
      const all = tops.current;
      const index = lastUpTo(all.length, (at) => all[at]?.seq ?? 0, place);
      const [row, next] = [all[index], all[index + 1]];
      if (!row) return false;
      const share = next ? Math.min(1, Math.max(0, (place - row.seq) / (next.seq - row.seq))) : 0;
      box.scrollTop = row.top + share * ((next?.top ?? row.top) - row.top) - LINE;
      const { pages: shown } = live.current;
      if (towards < 0 && index < 15) shown.older?.();
      if (towards > 0 && all.length - index < 15) shown.newer?.();
      return true;
    },
    [isLoaded, list, rowsNow],
  );
  /** What stands where may have changed since: folds were opened, the window turned. */
  const measure = useCallback(() => {
    tops.current = null;
  }, []);

  // Keys, for the whole chat ------------------------------------------------------------------------------------------
  const walks = axis.sections.length > 1;
  useEffect(() => {
    if (!walks) return;
    const pressed = (event: KeyboardEvent) => {
      const here = document.activeElement;
      if (!event.altKey || event.metaKey || event.ctrlKey || (event.key !== "ArrowUp" && event.key !== "ArrowDown"))
        return;
      if (event.defaultPrevented || inField(here) || !list.current?.parentElement?.contains(here)) return;
      event.preventDefault();
      step(event.key === "ArrowDown" ? 1 : -1, event.shiftKey);
    };
    document.addEventListener("keydown", pressed);
    return () => document.removeEventListener("keydown", pressed);
  }, [walks, list, step]);

  /** The sections that begin at a message of the talk, for the quiet lines between them. */
  const begins = useMemo(
    () => new Map(axis.sections.map((section, index) => [section.place, { section, index }])),
    [axis],
  );
  return {
    ...{ zone, times, axis, spot, begins, walks },
    ...{ go, goSection, goBack, leave, toEnd, step, sectionNow, follow, measure, isLoaded },
    list,
  };
}
