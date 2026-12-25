// Making the first Heinzel, from the chat's first start and from the first message: one request id, kept until hz
// confirms, so that a lost answer recovers the same Heinzel instead of making a second.
import type { QueryClient } from "@tanstack/react-query";
import { api, problem } from "@/api/client";
import { keys } from "@/api/keys";
import type { Look } from "@/heinzel/surprise";
import { isDurableSession } from "@/lib/chatIntent";

const REQUEST = "hz.chat.first-heinzel";

/** The request id for this name and look: kept until hz confirms, so a retry recovers the same Heinzel. */
function requestId(key: string): string {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(REQUEST) ?? "null");
    if (stored && typeof stored === "object" && "id" in stored && "name" in stored && typeof stored.id === "string") {
      if (stored.name === key) return stored.id;
    }
    const fresh = crypto.randomUUID();
    localStorage.setItem(REQUEST, JSON.stringify({ id: fresh, name: key }));
    return fresh;
  } catch {
    return crypto.randomUUID();
  }
}

/** Forget the first-start request: hz confirmed it, or the list already shows a Heinzel. */
export function settleFirstHeinzel() {
  try {
    localStorage.removeItem(REQUEST);
  } catch {
    // Nothing to forget without storage.
  }
}

/** Make it and return its id. The request stays open until `settleFirstHeinzel`, so asking again finds the same one. */
export async function makeFirstHeinzel(client: QueryClient, name: string, look: Look): Promise<string> {
  const { data, error, response } = await api.POST("/heinzel/new-chat", {
    body: { request_id: requestId(`${name}|${JSON.stringify(look)}`), name, appearance: look },
  });
  if (!response.ok || !data) throw problem(response.status, error);
  if (!isDurableSession(data.session_id)) throw new Error("Invalid creation acknowledgement");
  client.setQueryData(keys.heinzel.session(data.session_id), data);
  return data.session_id;
}
