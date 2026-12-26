// One conversation as hz keeps it, read the same way by its chat and by a box that is about to open that chat.
import { api, problem, type SchemaSessionSnapshot } from "@/api/client";

/** What a call answered, or the problem it told as an error. */
export async function result<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok && data !== undefined) return data;
  throw problem(response.status, error);
}

export async function readSession(sessionId: string, cursor?: string): Promise<SchemaSessionSnapshot> {
  const snapshot = await result(api.GET("/heinzel/session", { params: { query: { session_id: sessionId, cursor } } }));
  if (snapshot.session_id !== sessionId) throw new Error("Unexpected personal session");
  return snapshot;
}
