// A Heinzel's name, look and level are one profile with one revision, and hz saves a change only over the newest one.
// What this window has saved itself its person has seen: a press goes over that too, whichever part it changed and
// whatever the page has read by then. Only what somebody else changed is refused.
import type { QueryClient } from "@tanstack/react-query";

const saved = new WeakMap<QueryClient, Set<string>>();
const mark = (sessionId: string, revision: number) => `${sessionId} ${revision}`;

/** One save of a profile after the other, in the order of the presses. */
export const inTurn = (sessionId: string) => ({ id: `heinzel-profile-${sessionId}` });

/** hz answered a save of this window with `revision`. */
export function keepOwn(client: QueryClient, sessionId: string, revision: number): void {
  const own = saved.get(client) ?? new Set();
  saved.set(client, own.add(mark(sessionId, revision)));
}

/** The revision a press goes over: the one on the screen, `seen`, and from there each that this window made. */
export function newestSeen(client: QueryClient, sessionId: string, seen: number): number {
  let revision = seen;
  while (saved.get(client)?.has(mark(sessionId, revision + 1))) revision += 1;
  return revision;
}
