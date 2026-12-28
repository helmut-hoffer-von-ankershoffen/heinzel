// What stands above the field and goes with the next message, per chat. It outlives the chat's own drawing, so that a
// look at another chat takes nothing away. Only this small part comes with the chat; what prepares and sends a file
// (./carry) loads with the first one.
import { useCallback, useMemo, useSyncExternalStore } from "react";
import { keptOnDisk, onSignOut } from "@/lib/keptDrafts";
import type { Thing, Tile } from "./types";

/** The connector the person picked for the next message: the Heinzel looks there first. */
export type First = { place: string; name: string /** It was connected just now. */; isNew?: boolean };
type Row = { tiles: Tile[]; first: First | null; taken: number; heard: Set<() => void> };
const rows = new Map<string, Row>();
const NOTHING: Tile[] = [];
/** Small pictures of this window's things, so that a bubble shows them without asking hz for them again. */
const pictures = new Map<string, string>();
const PICTURES_KEPT = 60;

const row = (sessionId: string): Row => {
  let found = rows.get(sessionId);
  if (!found) {
    found = { tiles: NOTHING, first: null, taken: 0, heard: new Set() };
    rows.set(sessionId, found);
  }
  return found;
};

/** That there is something unsent, so that a reload knows to ask hz for it; without the mark nothing is asked. */
const mark = (sessionId: string) => `hz.chat.things.${sessionId}`;
const store = (): Storage => (keptOnDisk() ? localStorage : sessionStorage);
function noteUnsent(sessionId: string, tiles: Tile[]) {
  try {
    if (tiles.some((tile) => tile.state !== "refused")) store().setItem(mark(sessionId), "1");
    else store().removeItem(mark(sessionId));
  } catch {
    // No storage: a reload then starts with an empty row, and hz lets the things go after a day.
  }
}
export function hasUnsent(sessionId: string): boolean {
  try {
    return store().getItem(mark(sessionId)) !== null;
  } catch {
    return false;
  }
}

export const tilesOf = (sessionId: string): Tile[] => rows.get(sessionId)?.tiles ?? NOTHING;

export function setTiles(sessionId: string, change: (tiles: Tile[]) => Tile[]): void {
  const here = row(sessionId);
  const next = change(here.tiles);
  if (next === here.tiles) return;
  here.tiles = next;
  noteUnsent(sessionId, next);
  for (const listener of here.heard) listener();
}

export function setFirst(sessionId: string, first: First | null): void {
  const here = row(sessionId);
  here.first = first;
  for (const listener of here.heard) listener();
}

export const patchTile = (sessionId: string, key: string, patch: Partial<Tile>): void =>
  setTiles(sessionId, (tiles) => tiles.map((tile) => (tile.key === key ? { ...tile, ...patch } : tile)));

export function rememberPicture(id: string, shown: string): void {
  if (!shown) return;
  pictures.set(id, shown);
  while (pictures.size > PICTURES_KEPT) pictures.delete(pictures.keys().next().value as string);
}
export const pictureOf = (id: string): string => pictures.get(id) ?? "";

export const tileOf = (thing: Thing): Tile => {
  const shown = thing.preview ? `data:image/jpeg;base64,${thing.preview}` : pictureOf(thing.id);
  rememberPicture(thing.id, shown);
  return {
    key: thing.id,
    name: thing.name,
    bytes: thing.bytes,
    kind: thing.kind,
    shown,
    state: "here",
    part: 1,
    thing,
  };
};

/** Forget every row: nobody is signed in any more, and the next person sees nothing of it. */
export function forgetThings(): void {
  pictures.clear();
  for (const [sessionId, here] of rows) {
    here.first = null;
    setTiles(sessionId, () => NOTHING);
  }
}
onSignOut(forgetThings);

export type Things = {
  tiles: Tile[];
  /** At least one thing goes with the message. */
  any: boolean;
  /** Nothing is still on its way. */
  ready: boolean;
  /** Take what goes with the message that is sent now; the row is empty then. */
  take: () => Thing[];
  /** How many messages took something along since this page opened. */
  taken: number;
  /** The connector the next message begins with, by the person's own pick. */
  first: First | null;
  /** hz never got the message: its things stand above the field again, before what was added meanwhile. */
  giveBack: (things: Thing[] | undefined) => void;
  /** These don't go with the next message after all. */
  leave: (things: Thing[] | undefined) => void;
};

/** The things for the next message of this chat. */
export function useThings(sessionId: string): Things {
  const listen = useCallback(
    (listener: () => void) => {
      const { heard } = row(sessionId);
      heard.add(listener);
      return () => heard.delete(listener);
    },
    [sessionId],
  );
  const tiles = useSyncExternalStore(listen, () => tilesOf(sessionId));
  const first = useSyncExternalStore(listen, () => rows.get(sessionId)?.first ?? null);
  return useMemo(
    () => ({
      tiles,
      first,
      taken: rows.get(sessionId)?.taken ?? 0,
      any: tiles.some((tile) => tile.state === "here"),
      ready: tiles.every((tile) => tile.state !== "going"),
      take: () => {
        // The small pictures stay in this window's memory: the kept draft would grow too big with them.
        const things = tilesOf(sessionId).flatMap((tile) => (tile.thing ? [{ ...tile.thing, preview: "" }] : []));
        if (things.length) row(sessionId).taken += 1;
        setTiles(sessionId, () => NOTHING);
        return things;
      },
      giveBack: (things) => {
        if (things?.length)
          setTiles(sessionId, (now) => [
            ...things.filter((thing) => !now.some((tile) => tile.key === thing.id)).map(tileOf),
            ...now,
          ]);
      },
      leave: (things) => {
        if (things?.length)
          setTiles(sessionId, (now) => now.filter((tile) => !things.some((thing) => thing.id === tile.key)));
      },
    }),
    [sessionId, tiles, first],
  );
}

/** What went with a recorded message; one from before there were things has none. */
export const thingsOf = (message: { things?: Thing[] | null } | null | undefined): Thing[] => message?.things ?? [];

/** The ids a message goes out with, absent when nothing goes along. */
export const thingIds = (things: Thing[] | undefined): { things?: string[] } =>
  things?.length ? { things: things.map((thing) => thing.id) } : {};

/** Whether two messages carry the same things, as one that was tried again does. */
export const sameThings = (one: Parameters<typeof thingsOf>[0], other: Parameters<typeof thingsOf>[0]): boolean =>
  thingsOf(one)
    .map((thing) => thing.id)
    .join() ===
  thingsOf(other)
    .map((thing) => thing.id)
    .join();

/** A message kept in this window may only be without words when something goes along with it. */
export const areThings = (value: unknown): value is Thing[] =>
  Array.isArray(value) &&
  value.every(
    (thing: Partial<Thing> | null) =>
      typeof thing?.id === "string" && typeof thing.name === "string" && typeof thing.kind === "string",
  );
