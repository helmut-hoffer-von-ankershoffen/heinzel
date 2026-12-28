// What only the open chat knows of its Heinzel: the answer that runs, how the room grows with it, and what was measured.
// The view stands outside the chat, for it may be large in the page's place; so the chat says it here.
import { useLayoutEffect, useSyncExternalStore } from "react";
import type { Diagnostics } from "@/chat/ChatDiagnostics";
import type { Work } from "@/chat/WorkingLine";
import type { ChatRoom } from "./useRoom";

export type Known = {
  sessionId: string;
  room: ChatRoom;
  /** The answer that runs now, and whether it was asked to stop. */
  work: Work | null;
  stopping: boolean;
  /** What was measured of the turns in this window, for programmers. */
  turns: readonly { id: string; snapshot: Diagnostics }[];
  /** Asks for a look at this chat every five minutes; not there before the chat was read. */
  onCheckIn: (() => void) | undefined;
};

let known: Known | null = null;
const listeners = new Set<() => void>();
const say = (next: Known | null) => {
  known = next;
  for (const listener of listeners) listener();
};
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

export const useKnown = (): Known | null => useSyncExternalStore(subscribe, () => known);

const same = (one: Known, other: Known) =>
  one.sessionId === other.sessionId &&
  one.work === other.work &&
  one.stopping === other.stopping &&
  one.turns === other.turns &&
  !one.onCheckIn === !other.onCheckIn &&
  one.room.read.status === other.room.read.status &&
  one.room.read.data === other.room.read.data &&
  one.room.read.isFetching === other.room.read.isFetching &&
  one.room.room?.used === other.room.room?.used &&
  one.room.room?.limit === other.room.room?.limit &&
  one.room.room?.talk === other.room.room?.talk;

/** Say it anew whenever something in it is different. */
export function useSayKnown(now: Known): void {
  useLayoutEffect(() => {
    if (!known || !same(known, now)) say(now);
    // The presses of the last drawing, without drawing the view again for them.
    else Object.assign(known, now);
  });
  const { sessionId } = now;
  useLayoutEffect(
    () => () => {
      if (known?.sessionId === sessionId) say(null);
    },
    [sessionId],
  );
}

/** The chat that is about to open begins with a check-in. */
let checkInWanted: string | null = null;
export function askCheckIn(sessionId: string): void {
  checkInWanted = sessionId;
}
export function takeCheckIn(sessionId: string): boolean {
  if (checkInWanted !== sessionId) return false;
  checkInWanted = null;
  return true;
}
