// A chat with a Heinzel that lives on another computer of this person (ADR 0243). The page asks for the same operations
// as at home; those that name such a Heinzel go through this hz to the workspace it lives in, `/api/there/…`. Which
// Heinzels these are hz says with its list of them; it is remembered for a reload, and hz checks it with every request.
import { useSyncExternalStore } from "react";
import type { components } from "./schema";

type Neighbour = components["schemas"]["Neighbour"];
export type There = { connection: string; workspace: string };

const KEY = "hz.chats-there";
const NAMES = ["session_id", "durable_session"] as const;
const ACTIONS = "system/runner/chat/heinzel-actions";
const SESSIONS = "/api/heinzel/sessions";

function remembered(): Map<string, There> {
  try {
    return new Map(JSON.parse(sessionStorage.getItem(KEY) ?? "[]") as [string, There][]);
  } catch {
    return new Map();
  }
}

let known = remembered();
/** The chat a card stands in, and whose it is: a press names the card alone. */
const cards = new Map<string, string>();
/** The Heinzels that live here, and the chats their cards stand in: no other computer can take one of them over. */
let here = new Set<string>();
const cardsHere = new Set<string>();
const listeners = new Set<() => void>();

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** Where a Heinzel lives whose chat is open here; nothing for one that lives here. */
export const livesThere = (id: string): There | undefined => known.get(id);
export const useThere = (id: string): There | undefined => useSyncExternalStore(subscribe, () => known.get(id));

/** What hz said of the Heinzels elsewhere. One whose chats were closed stays: its requests must never be asked here. */
export function heardOf(neighbours: readonly Neighbour[]): void {
  const next = new Map<string, There>();
  for (const { id, connection, workspace, chats } of neighbours) {
    if (here.has(id)) continue;
    const before = known.get(id);
    if (!chats && !before) continue;
    next.set(
      id,
      before?.connection === connection && before.workspace === workspace ? before : { connection, workspace },
    );
  }
  if (next.size === known.size && [...next].every(([id, there]) => known.get(id) === there)) return;
  remember(next);
}

/** Who lives here, as hz lists them: what is written to one of them stays here, whoever else names it. */
export function livesHere(ids: readonly string[]): void {
  here = new Set(ids);
  if ([...known.keys()].some((id) => here.has(id))) remember(new Map([...known].filter(([id]) => !here.has(id))));
}

function remember(next: Map<string, There>): void {
  known = next;
  try {
    sessionStorage.setItem(KEY, JSON.stringify([...next]));
  } catch {
    // Then a reload hears it from hz again.
  }
  for (const listener of listeners) listener();
}

/** The cards of hz itself: they run a command or set something, so they are pressed where the Heinzel lives. The lists
 * of `_between_reach.py`; that computer decides by them as well. */
const FOR_ONCE = ["mail", "tracker", "ui.browser"];
const PARTS_OF_HZ = [
  "ai",
  "document",
  "graph",
  "heinzel",
  "org",
  "report",
  "shot",
  "suggest",
  "system",
  "team",
  "ui",
  "work",
];
export const staysThere = (module: string): boolean =>
  !FOR_ONCE.includes(module) && PARTS_OF_HZ.includes(module.split(".")[0] ?? "");

async function whose(request: Request, url: URL): Promise<string | undefined> {
  for (const name of NAMES) {
    const id = url.searchParams.get(name);
    if (id) return known.has(id) ? id : undefined;
  }
  const card = url.searchParams.get("session");
  if (card) return cards.get(card);
  if (request.method !== "POST") return undefined;
  const said: unknown = await request
    .clone()
    .json()
    .catch(() => null);
  const id = said && typeof said === "object" && "session_id" in said ? said.session_id : undefined;
  return typeof id === "string" && known.has(id) ? id : undefined;
}

/** The request as it goes out: to the workspace of the Heinzel it is about, or as it is. */
async function onItsWay(request: Request): Promise<Request> {
  const url = new URL(request.url);
  if (url.origin !== window.location.origin || !url.pathname.startsWith("/api/")) return request;
  // The Contracts screen names the workspace as well as the Heinzel, even if an id appears on two Macs.
  if (url.pathname === "/api/heinzel/workflow" || url.pathname.startsWith("/api/there/")) return request;
  const id = await whose(request, url);
  const there = id && known.get(id);
  if (!there) return request;
  url.pathname = `/api/there/${there.connection}/${id}/${url.pathname.slice("/api/".length)}`;
  const { method, headers, signal } = request;
  const body = method === "POST" ? await request.text() : "";
  return new Request(url, { method, headers, signal, ...(body ? { body } : {}) });
}

const read = (response: Response): Promise<unknown> =>
  response
    .clone()
    .json()
    .catch(() => null);

/** What this hz says of its own. */
async function learns(path: string, response: Response): Promise<Response> {
  if (!response.ok) return response;
  const said = await read(response);
  if (path === SESSIONS) {
    const list = said && typeof said === "object" && "sessions" in said ? said.sessions : null;
    // One that moved away stays on this list as retired; where a retired one lives, hz's neighbours say.
    if (Array.isArray(list))
      livesHere(list.filter((each) => each?.state !== "retired").map((each) => String(each?.session_id)));
  } else if (Array.isArray(said)) for (const chat of said) cardsHere.add(String(chat?.id));
  return response;
}

/** `request`, sent where it belongs. Without a Heinzel elsewhere it goes out in this very moment, as it always did. */
export function sendWhereItBelongs(request: Request, init?: RequestInit): Promise<Response> {
  const { pathname } = new URL(request.url);
  const own = pathname === SESSIONS || pathname === `/api/${ACTIONS}`;
  if (known.size === 0) {
    const sent = globalThis.fetch(request, init);
    return own ? sent.then((response) => learns(pathname, response)) : sent;
  }
  return (async () => {
    const asked = await onItsWay(request);
    const response = await globalThis.fetch(asked, init);
    if (asked === request) return own ? learns(pathname, response) : response;
    if (response.ok && asked.url.includes(`/${ACTIONS}?`)) {
      const id = new URL(asked.url).searchParams.get("durable_session");
      const chats = await read(response);
      if (id && Array.isArray(chats))
        for (const chat of chats) if (!cardsHere.has(String(chat?.id))) cards.set(String(chat?.id), id);
    }
    return response;
  })();
}
