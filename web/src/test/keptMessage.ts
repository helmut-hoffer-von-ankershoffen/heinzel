// The messages a chat keeps in this browser, each in an entry of its own (`@/chat/keptMessages`).
import { DRAFT_PREFIX } from "@/lib/keptDrafts";

const start = (sessionId: string) => `${DRAFT_PREFIX}${sessionId}/`;

export function keptMessages(sessionId: string, area: Storage = localStorage) {
  return Object.keys(area)
    .filter((key) => key.startsWith(start(sessionId)))
    .map((key) => JSON.parse(area.getItem(key) ?? "null"));
}

/** Another window of the Mac app keeps a message, or (without `request`) lets it go; the page hears so as from any. */
export function otherWindow(sessionId: string, id: string, place?: string, request: object = {}): void {
  const key = start(sessionId) + id;
  if (place) {
    const entry = {
      version: 1,
      session_id: sessionId,
      saved_at: Date.now(),
      by: "another window",
      place,
      unsent: true,
    };
    localStorage.setItem(key, JSON.stringify({ ...entry, request: { request_id: id, message: id, ...request } }));
  } else localStorage.removeItem(key);
  window.dispatchEvent(new StorageEvent("storage", { key, storageArea: localStorage }));
}
