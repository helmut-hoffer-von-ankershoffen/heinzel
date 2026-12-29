// One conversation as hz keeps it, read the same way by its chat and by a box that is about to open that chat.
import { queryOptions, replaceEqualDeep } from "@tanstack/react-query";
import { api, problem, type SchemaSessionMessage, type SchemaSessionSnapshot } from "@/api/client";
import { keys } from "@/api/keys";
import { newer, numbered } from "@/heinzel/news";

/** What a call answered, or the problem it told as an error. */
export async function result<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok && data !== undefined) return numbered(data, response);
  throw problem(response.status, error);
}

export async function readSession(sessionId: string, cursor?: string): Promise<SchemaSessionSnapshot> {
  const snapshot = await result(api.GET("/heinzel/session", { params: { query: { session_id: sessionId, cursor } } }));
  if (snapshot.session_id !== sessionId) throw new Error("Unexpected personal session");
  return snapshot;
}

/**
 * The conversation read anew, with every message that is as it was kept as the very same object, so that nothing draws
 * it again. By its id and not by its place: hz sends the newest fifty, and each new one moves all the others up.
 */
export function sharedSession(before: unknown, now: unknown): unknown {
  const [was, is] = [before, now] as [SchemaSessionSnapshot | undefined, SchemaSessionSnapshot];
  if (!was?.messages || !is?.messages || was.session_id !== is.session_id) return replaceEqualDeep(was, is);
  // The answer that has just ended stands here already: a read that began before its place in the record is older.
  const missing = ({ id, seq }: SchemaSessionMessage) =>
    seq > is.last_seq && !is.messages?.some((one) => one.id === id);
  if (was.messages.some(missing)) return was;
  const known = new Map(was.messages.map((message) => [message.id, message]));
  const read = is.messages.map((message) => replaceEqualDeep(known.get(message.id), message));
  const same = read.length === was.messages.length && read.every((message, at) => message === was.messages?.[at]);
  const messages = same ? was.messages : read;
  const { messages: _was, ...rest } = was;
  const { messages: _is, ...next } = is;
  const others = replaceEqualDeep(rest, next);
  return same && others === rest ? was : { ...others, messages };
}

/**
 * The newest page of a conversation, and with it the Heinzel's name, look and state: one read for its chat, its page and
 * every box about it. A read that began before what stands there is not taken: hz numbers its answers (`newer`).
 */
export const sessionOptions = (sessionId: string) =>
  queryOptions({
    queryKey: keys.heinzel.session(sessionId),
    queryFn: () => readSession(sessionId),
    structuralSharing: newer(sharedSession),
    retry: false,
  });
