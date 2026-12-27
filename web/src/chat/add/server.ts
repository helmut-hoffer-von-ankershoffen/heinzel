// What hz answers about the things of a chat (ADR 0214). A file goes up by XMLHttpRequest, the only way a page learns
// how much of it has left; everything else is an ordinary call.
import { api, problem, unwrap } from "@/api/client";
import { token } from "@/api/token";
import type { Adding, Thing } from "./types";

/** What this chat takes, asked once in a while and not for every file. */
const known = new Map<string, { at: number; adding: Promise<Adding> }>();
const KNOWN_MS = 5 * 60_000;
export function adding(sessionId: string): Promise<Adding> {
  const found = known.get(sessionId);
  if (found && Date.now() - found.at < KNOWN_MS) return found.adding;
  const asked = unwrap(api.GET("/heinzel/adding", { params: { query: { session_id: sessionId } } }));
  known.set(sessionId, { at: Date.now(), adding: asked });
  asked.catch(() => known.delete(sessionId));
  return asked;
}

/** What was added and not sent, in the order it was added. */
export const unsent = async (sessionId: string): Promise<Thing[]> =>
  (
    await unwrap(api.GET("/heinzel/files", { params: { query: { session_id: sessionId, unsent: true } } }))
  ).files.toReversed();

/** What went to it in this chat, newest first. */
export const sentThings = async (sessionId: string): Promise<Thing[]> =>
  (await unwrap(api.GET("/heinzel/files", { params: { query: { session_id: sessionId, unsent: false } } }))).files;

export const dropThing = (sessionId: string, file: string) =>
  unwrap(api.POST("/heinzel/file-drop", { body: { session_id: sessionId, file } }));

export const viewThing = (sessionId: string, file: string, page = 1, large = true) =>
  unwrap(api.GET("/heinzel/file-view", { params: { query: { session_id: sessionId, file, page, large } } }));

export const folder = (path: string | null) =>
  unwrap(api.GET("/heinzel/folders", { params: { query: path === null ? {} : { path } } }));
export const addFolder = (sessionId: string, path: string, change: boolean) =>
  unwrap(api.POST("/heinzel/folder-add", { body: { session_id: sessionId, path, change } }));

/** The bytes as base64, read by the browser beside the page's own work. */
const base64 = (file: Blob): Promise<string> =>
  new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).replace(/^[^,]*,/, ""));
    reader.onerror = () => reject(reader.error ?? new Error("unreadable"));
    reader.readAsDataURL(file);
  });

export async function sendFile(
  sessionId: string,
  name: string,
  file: Blob,
  onPart: (part: number) => void,
  signal: AbortSignal,
): Promise<Thing> {
  const content = await base64(file);
  signal.throwIfAborted();
  // Put together from parts: a string of 27 MB through JSON.stringify would hold the page.
  const head = JSON.stringify({ session_id: sessionId, name }).slice(0, -1);
  const body = new Blob([head, ',"content":"', content, '"}'], { type: "application/json" });
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `${window.location.origin}/api/heinzel/file-add`);
    request.setRequestHeader("Content-Type", "application/json");
    const value = token();
    if (value) request.setRequestHeader("Authorization", `Bearer ${value}`);
    request.responseType = "json";
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onPart(event.loaded / event.total);
    };
    request.onload = () =>
      request.status >= 200 && request.status < 300 && request.response
        ? resolve(request.response as Thing)
        : reject(problem(request.status, request.response));
    request.onerror = () => reject(new Error("offline"));
    signal.addEventListener("abort", () => {
      request.abort();
      reject(signal.reason);
    });
    request.send(body);
  });
}
