// One conversation as hz keeps it, read the same way by its chat and by a box that is about to open that chat.
import { api, problem, type SchemaSessionSnapshot } from "@/api/client";

export async function readSession(sessionId: string, cursor?: string): Promise<SchemaSessionSnapshot> {
  const { data, error, response } = await api.GET("/heinzel/session", {
    params: { query: { session_id: sessionId, cursor } },
  });
  if (!response.ok || !data) throw problem(response.status, error);
  if (data.session_id !== sessionId) throw new Error("Unexpected personal session");
  return data;
}
