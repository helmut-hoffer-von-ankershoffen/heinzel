// Takes files from a picker, a paste or a drop, shows each at once and carries it to hz. Two at a time: the tiles move,
// and the page and hz have room for what the person does meanwhile.
import { ApiError } from "@/api/client";
import { t } from "@/i18n";
import { isPicture, preparePicture } from "./picture";
import { addFolder, adding, dropThing, sendFile, unsent } from "./server";
import { hasUnsent, patchTile, rememberPicture, setTiles, tileOf, tilesOf } from "./things";
import type { Adding, ThingKind, Tile } from "./types";

const AT_ONCE = 2;
let running = 0;
const waiting: (() => Promise<void>)[] = [];
const ending = new Map<string, AbortController>();

function next() {
  while (running < AT_ONCE) {
    const work = waiting.shift();
    if (!work) return;
    running += 1;
    void work().finally(() => {
      running -= 1;
      next();
    });
  }
}

const kindOf = (file: File): ThingKind => {
  if (isPicture(file)) return "picture";
  if (/\.pdf$/i.test(file.name) || file.type === "application/pdf") return "pdf";
  return /\.(csv|tsv|xlsx?|ods|numbers)$/i.test(file.name) ? "table" : "text";
};

const ends = (name: string, endings: string[]) => {
  const lower = name.toLowerCase();
  return endings.some((ending) => lower.endsWith(ending.startsWith(".") ? ending : `.${ending}`));
};

/** Why a file does not go up at all, known before a byte of it has left. */
function refusal(file: File, takes: Adding): string {
  if (file.size === 0) return t("add.no.empty", { name: file.name });
  if (isPicture(file) && !takes.pictures) return takes.pictures_why;
  if (!isPicture(file) && takes.endings.length && !ends(file.name, takes.endings) && !takes.accept.includes(file.type))
    return t("add.no.kind", { name: file.name });
  // A photo is made smaller first, so its size only counts afterwards.
  if (!isPicture(file) && file.size > takes.most_bytes)
    return t("add.no.big", { name: file.name, most: Math.floor(takes.most_bytes / 1_000_000) });
  return "";
}

const said = (reason: unknown, name: string): string =>
  reason instanceof ApiError && !/^HTTP \d+$/.test(reason.message) ? reason.message : t("add.no.lost", { name });

async function carry(sessionId: string, key: string, file: File): Promise<void> {
  const there = () => tilesOf(sessionId).some((tile) => tile.key === key);
  if (!there()) return;
  const refuse = (why: string) => patchTile(sessionId, key, { state: "refused", why });
  const end = new AbortController();
  ending.set(key, end);
  try {
    // Only what hz would refuse anyway is held back here; when it can't say what it takes, it judges the file itself.
    const takes = await adding(sessionId).catch(() => null);
    const why = takes && refusal(file, takes);
    if (why) return refuse(why);
    const { file: goes, name } = isPicture(file)
      ? await preparePicture(file, (shown) => patchTile(sessionId, key, { shown }))
      : { file, name: file.name };
    if (takes && goes.size > takes.most_bytes)
      return refuse(t("add.no.big", { name: file.name, most: Math.floor(takes.most_bytes / 1_000_000) }));
    if (!there()) return;
    let told = 0;
    const thing = await sendFile(
      sessionId,
      name,
      goes,
      (part) => {
        // Twenty steps are smooth enough for a ring of this size, and spare the page the rest.
        if (part - told < 0.05 && part < 1) return;
        told = part;
        patchTile(sessionId, key, { part });
      },
      end.signal,
    );
    const shown = tilesOf(sessionId).find((tile) => tile.key === key)?.shown || tileOf(thing).shown;
    rememberPicture(thing.id, shown);
    if (there())
      patchTile(sessionId, key, { state: "here", part: 1, thing, kind: thing.kind, bytes: thing.bytes, shown });
    else void dropThing(sessionId, thing.id).catch(() => {}); // taken out while it went up
  } catch (reason) {
    if (!end.signal.aborted) refuse(said(reason, file.name));
  } finally {
    ending.delete(key);
  }
}

const add = (sessionId: string, tile: Omit<Tile, "key" | "part" | "shown">): string => {
  const key = crypto.randomUUID();
  setTiles(sessionId, (tiles) => [...tiles, { key, part: 0, shown: "", ...tile }]);
  return key;
};

/** Add these files to the next message of this chat. */
export function addFiles(sessionId: string, files: File[]): void {
  const room = async () => {
    const most = await adding(sessionId).then(
      (takes) => takes.most_files,
      () => 10,
    );
    // What is too much says so once, on one tile, and the ones before it go on.
    const counted = tilesOf(sessionId).filter((tile) => tile.state !== "refused");
    const over = counted.slice(most);
    if (!over.length) return;
    const gone = new Set(over.map((tile) => tile.key));
    for (const key of gone) ending.get(key)?.abort();
    setTiles(sessionId, (tiles) => [
      ...tiles.filter((tile) => !gone.has(tile.key)),
      { ...(over[0] as Tile), key: crypto.randomUUID(), state: "refused", why: t("add.no.many", { count: most }) },
    ]);
  };
  const keyed = files.map((file) => ({
    file,
    key: add(sessionId, { name: file.name, bytes: file.size, kind: kindOf(file), state: "going" }),
  }));
  void room().then(() => {
    for (const { file, key } of keyed) waiting.push(() => carry(sessionId, key, file));
    next();
  });
}

/** Say on a tile of its own that this does not go this way. */
export const refuseThing = (sessionId: string, name: string, why: string, kind: ThingKind = "folder") =>
  add(sessionId, { name, bytes: 0, kind, state: "refused", why });

/** Take a thing out: from the row at once, and from hz as soon as it hears of it. */
export function takeOut(sessionId: string, tile: Tile): void {
  ending.get(tile.key)?.abort();
  setTiles(sessionId, (tiles) => tiles.filter((other) => other.key !== tile.key));
  // What went with an earlier message too stays there. hz lets go of a file nobody sent after a day anyway, so a call
  // that fails costs nothing; a folder is taken back with this.
  if (tile.thing && !tile.thing.sent) void dropThing(sessionId, tile.thing.id).catch(() => {});
}

export async function takeFolder(sessionId: string, path: string, change: boolean): Promise<void> {
  const thing = await addFolder(sessionId, path, change);
  setTiles(sessionId, (tiles) => [...tiles.filter((tile) => tile.key !== thing.id), tileOf(thing)]);
}

/** After a reload: what was added and not sent stands there again. */
export async function bringBack(sessionId: string): Promise<void> {
  if (!hasUnsent(sessionId) || tilesOf(sessionId).length) return;
  const things = await unsent(sessionId);
  setTiles(sessionId, (tiles) => {
    const back = things.filter((thing) => !tiles.some((tile) => tile.thing?.id === thing.id)).map(tileOf);
    return back.length || tiles.length ? [...back, ...tiles] : [...tiles];
  });
}
