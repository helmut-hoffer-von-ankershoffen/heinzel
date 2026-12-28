// How a chat is read whose Heinzel lives on another computer (ADR 0243). While that one is away nobody can read what was
// said, but one can write: an empty conversation stands in for it, and what is written waits in this hz.
import type { QueryClient } from "@tanstack/react-query";
import { ApiError, api, type SchemaSessionSnapshot, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { livesThere } from "@/api/there";
import { readSession } from "@/chat/sessionQuery";

type Neighbours = components["schemas"]["Neighbours"];

/** No Heinzel has it: the conversation that stands in for one that can't be read now. */
const STANDS_IN = -1;
export const standsIn = (snapshot: SchemaSessionSnapshot | undefined): boolean =>
  snapshot?.profile_revision === STANDS_IN;

const has = (reason: unknown, ...codes: string[]) =>
  reason instanceof ApiError && reason.code !== undefined && codes.includes(reason.code);
/** The other workspace doesn't answer now; nothing was done there that it did not say. */
export const isAway = (reason: unknown): boolean => has(reason, "away", "not-now");
/** What was written waits here and goes there by itself. */
export const isKept = (reason: unknown): boolean => has(reason, "kept");
/** One of the two sides doesn't let chats open any more. */
export const isClosed = (reason: unknown): boolean => has(reason, "chats-closed");

export async function readChat(client: QueryClient, sessionId: string): Promise<SchemaSessionSnapshot> {
  const there = livesThere(sessionId);
  if (!there) return readSession(sessionId);
  const known = () =>
    client.getQueryData<Neighbours>(keys.heinzel.neighbours)?.heinzels.find(({ id }) => id === sessionId);
  try {
    const read = await readSession(sessionId);
    if (known()?.there === false) void client.invalidateQueries({ queryKey: keys.heinzel.neighbours });
    return read;
  } catch (reason) {
    if ((isAway(reason) && known()?.there !== false) || isClosed(reason))
      void client.invalidateQueries({ queryKey: keys.heinzel.neighbours });
    const before = client.getQueryData<SchemaSessionSnapshot>(keys.heinzel.session(sessionId));
    if (!isAway(reason) || (before && !standsIn(before))) throw reason;
    const one = known() ?? (await unwrap(api.GET("/heinzel/neighbours"))).heinzels.find(({ id }) => id === sessionId);
    if (!one) throw reason;
    return {
      session_id: sessionId,
      heinzel_id: sessionId,
      kind: "heinzel",
      name: one.name,
      state: "active",
      ...(one.look ? { appearance: one.look } : {}),
      messages: [],
      has_more: false,
      last_seq: 0,
      profile_revision: STANDS_IN,
      costs: { all_month_max_usd: 0, jobs_day_max_usd: 0, message_max_usd: 0, session_max_usd: 0, spent_usd: 0 },
    } as unknown as SchemaSessionSnapshot;
  }
}
