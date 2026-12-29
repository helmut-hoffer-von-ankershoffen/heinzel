// The one door into what this page keeps about Heinzels. hz tells every change once, with a number that only grows and
// with the Heinzel as it stands now (`HeinzelNews`): over its stream, or in the answer of a press. From here it goes into
// every answer that shows the Heinzel, and only what the change is about is read anew. What the person has just pressed
// lies on top until hz has answered; an answer from before a change is never taken for one from after it.
import {
  hashKey,
  type Query,
  type QueryClient,
  type QueryKey,
  replaceEqualDeep,
  useQueryClient,
} from "@tanstack/react-query";
import { useCallback, useSyncExternalStore } from "react";
import type { SchemaSessionSnapshot } from "@/api/client";
import { keys } from "@/api/keys";
import { answers, forgetNumbers, isAsNewAs, numberOf } from "@/api/numbers";
import type { components } from "@/api/schema";
import { drawsLooks, isOnlyLook, isTold, kindsAbout, LIST, type NewsPart, othersIn } from "./newsParts";

export { numbered } from "@/api/numbers";

export type HeinzelNews = components["schemas"]["HeinzelNews"];
export type HeinzelNow = components["schemas"]["HeinzelNow"];
type Snapshot = SchemaSessionSnapshot;
type Row = components["schemas"]["SessionSummary"];
type List = components["schemas"]["SessionList"];
type Level = components["schemas"]["LevelView"];
/** What of a Heinzel is drawn in many places at once, and can be pressed. */
export type Shown = Pick<Row, "name" | "appearance" | "state">;
/** A Heinzel as any figure draws it; `look` is what hz keeps, for `appearanceLook`. */
export type Now = { name: string; look: Row["appearance"]; mood: Row["mood"]; state: Row["state"] };

/** The newest this page knows of one Heinzel, whoever said it. */
type Known = { seq: number; number: number; shown: Shown; mood?: Row["mood"]; revision?: number; row?: Row };

/** How many reads one change may have on their way: a browser asks one hz for six things at once, a press among them. */
const AT_ONCE = 3;
/** The conversation, its cards, its Undo and its AI: what the person looks at is read before the rest, and waits for none
 * of it. Behind the rest of an answer before it, a new AI stood there two seconds late. */
const FIRST = ["session", "jobs", "changes", "level"];
const placeOf = ({ queryKey }: Query) => {
  const at = FIRST.indexOf(String(queryKey[1]));
  return at < 0 ? FIRST.length : at;
};

const known = new Map<string, Known>();
const newest = new Map<string, HeinzelNow>();
/** What is pressed and lies on top; `request`: the id under which hz counts it. */
const presses = new Map<string, { look: Partial<Shown>; request: string }[]>();
/** Up to which number each part was told: of one Heinzel, of no one ("") and of any (null). */
const told = new Map<string | null, Map<string, number>>();
/** Answers from before this number are old, whatever they are about: nobody told this page what came in between. */
let floor = 0;
let heardUpTo = 0;

/** Deleted for good: no list shows these again, whatever an answer from before says. */
const gone = new Set<string>();
/** Being deleted in this window: its page and its chat stay until the person has read what came of it. */
const leaving = new Set<string>();

const listeners = new Set<() => void>();
let version = 0;
const changed = () => {
  version += 1;
  for (const listener of listeners) listener();
};
const listen = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

/** Everything up to here has come to this page; before the first news it is how new its oldest answer is. */
export const newsNumber = (): number => heardUpTo || answers().least;

/** Whether this Heinzel is known here as it was after that entry of its record. */
export const knows = (id: string, seq: number): boolean => (known.get(id)?.seq ?? 0) >= seq;

/** Whether the news that make this true are here, now or within `ms`; before the first news nothing is on its way. */
export function hasCome(there: () => boolean, ms: number): Promise<boolean> {
  if (there() || !heardUpTo) return Promise.resolve(there());
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      stop();
      resolve(there());
    };
    const timer = setTimeout(done, ms);
    const stop = listen(() => there() && done());
  });
}

/** Somebody else is signed in here, or the page begins anew: nothing of before is known. */
export function forgetNews(): void {
  for (const each of [known, newest, presses, told, met, gone, leaving]) each.clear();
  [floor, heardUpTo] = [0, 0];
  forgetNumbers();
  changed();
}

// What is shown ------------------------------------------------------------------------------------------------------

const sameLook = (one: Partial<Shown>, other: Partial<Shown>) =>
  one.name === other.name &&
  one.state === other.state &&
  replaceEqualDeep(one.appearance, other.appearance) === one.appearance;
const lookOf = ({ name, appearance, state }: Shown): Shown => ({ name, appearance, state });

/** Keep this one if it is the newest. A copy that was only touched here has no number: it says nothing new, unless it is
 * `real`, as what hz answered to a press. */
function learn(id: string, one: Known, real = one.number > 0): void {
  const before = known.get(id);
  if (before && (one.seq < before.seq || (one.seq === before.seq && one.number <= before.number))) return;
  if (!before && !real) return;
  const mood = one.mood === undefined ? before?.mood : one.mood;
  known.set(id, { ...one, mood, revision: one.revision ?? before?.revision, row: one.row ?? before?.row });
  if (!before || before.mood !== mood || !sameLook(before.shown, one.shown)) changed();
}

const pressedOn = (id: string): Partial<Shown> => Object.assign({}, ...(presses.get(id) ?? []).map(({ look }) => look));

/** What stands in an answer, or the news where they are newer, and on top what is pressed. `again`: also when as new. */
function lookNow(id: string, then: Shown, seq: number, again = false): Shown {
  const now = known.get(id);
  const newer = now && (now.seq > seq || (again && now.seq === seq));
  return { ...lookOf(newer ? now.shown : then), ...pressedOn(id) };
}

function laidRow(row: Row, number: number | undefined, again = false): Row {
  learn(row.session_id, { seq: row.last_seq, number: number ?? 0, shown: lookOf(row), mood: row.mood ?? null, row });
  const now = known.get(row.session_id);
  // Its mood, what it does and what waits change also without a new entry in its record.
  const newer =
    now?.row && (now.seq > row.last_seq || (now.seq === row.last_seq && now.number > (number ?? now.number)));
  const base = newer && now.row ? now.row : row;
  const look = lookNow(row.session_id, base, base.last_seq, again);
  return sameLook(base, look) ? base : { ...base, ...look };
}

function laidList(list: List, number: number | undefined, again = false): List {
  const rows = list.sessions?.filter((row) => !gone.has(row.session_id)).map((row) => laidRow(row, number, again));
  return rows?.length !== list.sessions?.length || rows?.some((row, at) => row !== list.sessions?.[at])
    ? { ...list, sessions: rows }
    : list;
}

/** Its messages and its place in the record stay those of the answer: only a real one says how new they are. */
function laidSnapshot(one: Snapshot, number: number | undefined, again = false): Snapshot {
  const id = one.session_id;
  learn(id, { seq: one.last_seq, number: number ?? 0, shown: lookOf(one), revision: one.profile_revision });
  const now = known.get(id);
  const look = lookNow(id, one, one.last_seq, again);
  const revision = Math.max(one.profile_revision, now?.revision ?? 0);
  return sameLook(one, look) && revision === one.profile_revision
    ? one
    : { ...one, ...look, profile_revision: revision };
}

const has = <K extends string>(data: unknown, ...names: K[]): data is Record<K, unknown> =>
  typeof data === "object" && data !== null && names.every((name) => name in data);

function laid(data: unknown, number: number | undefined): unknown {
  if (
    has(data, "sessions") &&
    Array.isArray(data.sessions) &&
    data.sessions.every((one) => has(one, "last_seq", "state"))
  )
    return laidList(data as unknown as List, number);
  if (has(data, "session_id", "last_seq", "profile_revision", "state"))
    return laidSnapshot(data as unknown as Snapshot, number);
  return data;
}

type Share = (before: unknown, now: unknown) => unknown;

/** For `structuralSharing`: an answer that began before the one that stands here is not taken, however late it comes. */
export const newer =
  (share: Share = (before, now) => replaceEqualDeep(before, now)): Share =>
  (before, now) => {
    const [was, is] = [numberOf(before), numberOf(now)];
    if (was && is && is < was) return before;
    const kept = share(before, laid(now, is));
    if (is ?? was) isAsNewAs(kept, is ?? was ?? 0);
    return kept;
  };

/** Another content for an answer that stays as old as it is, and stays marked as old if it was. */
function put<T>(query: Query<T> | undefined, make: (data: T) => T): void {
  const data = query?.state.data;
  if (!query || data === undefined) return;
  const next = make(data);
  if (next === data) return;
  const { isInvalidated, dataUpdatedAt } = query.state;
  query.setData(next, { updatedAt: dataUpdatedAt, manual: true });
  if (isInvalidated) query.invalidate();
}

/** Lay what is known of this Heinzel over every answer that shows it. */
function layOver(client: QueryClient, id: string): void {
  const cache = client.getQueryCache();
  put(cache.find<List>({ queryKey: keys.heinzel.sessions, exact: true }), (list) => {
    const row = known.get(id)?.row;
    const isNew = row && !gone.has(id) && list.sessions && !list.sessions.some((one) => one.session_id === id);
    const all = isNew ? { ...list, sessions: inOrder([...(list.sessions ?? []), row]) } : list;
    const next = laidList(all, undefined, true);
    return next === list ? list : { ...next, sessions: inOrder(next.sessions ?? []) };
  });
  put(cache.find<Snapshot>({ queryKey: keys.heinzel.session(id), exact: true }), (one) =>
    laidSnapshot(one, undefined, true),
  );
}

/** As hz lists them: whoever changed last is first. */
const inOrder = (rows: Row[]): Row[] =>
  rows.toSorted((a, b) => b.updated_at.localeCompare(a.updated_at) || b.session_id.localeCompare(a.session_id));

const knownFrom = (one: Snapshot): Known => ({
  seq: one.last_seq,
  number: numberOf(one) ?? 0,
  shown: lookOf(one),
  revision: one.profile_revision,
});

/** What hz answered to a press, or any answer that has the whole Heinzel: at once wherever it stands. */
export function takeSnapshot(client: QueryClient, now: Snapshot): void {
  learn(now.session_id, knownFrom(now), true);
  client.setQueryData<Snapshot>(keys.heinzel.session(now.session_id), (shown) =>
    shown && shown.last_seq > now.last_seq ? shown : now,
  );
  layOver(client, now.session_id);
}

/**
 * Shown at once and over everything, until hz has counted it: the news say so by its `request`, also while the answer is
 * still on its way, and what comes after is drawn at once. Call what this gives back when hz has answered. If hz has
 * refused, what stood there before, or what was told since, is there again.
 */
export function pressed(client: QueryClient, id: string, look: Partial<Shown>, request = ""): () => void {
  if (!presses.get(id)?.length) {
    const own = client.getQueryData<Snapshot>(keys.heinzel.session(id));
    const row = client.getQueryData<List>(keys.heinzel.sessions)?.sessions?.find((one) => one.session_id === id);
    if (row)
      learn(id, { seq: row.last_seq, number: numberOf(row) ?? 0, shown: lookOf(row), mood: row.mood, row }, true);
    if (own) learn(id, knownFrom(own), true);
  }
  const one = { look, request };
  presses.set(id, [...(presses.get(id) ?? []), one]);
  const show = () => {
    layOver(client, id);
    changed();
  };
  show();
  return () => {
    const all = presses.get(id);
    if (!all?.includes(one)) return;
    presses.set(
      id,
      all.filter((each) => each !== one),
    );
    show();
  };
}

/** hz has counted these: they lie on top no more, nor does what was pressed before the last of them. */
function counted(id: string, requests: readonly string[]): void {
  const all = presses.get(id) ?? [];
  const last = all.findLastIndex(({ request }) => request !== "" && requests.includes(request));
  if (last >= 0) presses.set(id, all.slice(last + 1));
}

/** Whether hz has counted this press, now or in a moment: its answer can be lost on the way while the news of it come. */
export const hasCounted = (id: string, request: string, ms = 1_000): Promise<boolean> =>
  hasCome(() => !!newest.get(id)?.presses?.includes(request), ms);

/** How a Heinzel stands now, for any figure: what is told, else the list, else what the figure was given. */
export function useNow(id: string | null | undefined, then: Partial<Now>): Partial<Now> {
  useSyncExternalStore(listen, () => version);
  const client = useQueryClient();
  const follow = useCallback(
    (again: () => void) => client.getQueryCache().subscribe(({ query }) => query.queryKey[1] === LIST && again()),
    [client],
  );
  const row = useSyncExternalStore(follow, () => (id ? listed(client, id) : undefined));
  if (!id) return then;
  const now = known.get(id);
  const best = now && (!row || row.last_seq <= now.seq) ? now.shown : row;
  if (!best) return then;
  const { name, appearance, state } = { ...lookOf(best), ...pressedOn(id) };
  const mood = best === row || now?.mood === undefined ? (row?.mood ?? then.mood) : now.mood;
  return { name, look: appearance, mood, state };
}

/**
 * The tags on its page: those that came with the news where they are newer than what was read. So they are there with
 * the change, and do not wait until the whole page is read anew.
 */
export function useTagsNow(id: string, read: { row: { tags: string[] } } | undefined): string[] {
  useSyncExternalStore(listen, () => version);
  const now = newest.get(id);
  return (now?.tags && now.number > (numberOf(read) ?? 0) ? now.tags : read?.row.tags) ?? [];
}

// Cards --------------------------------------------------------------------------------------------------------------

/** How much this page had heard when each card was first drawn: news from before it can't know the card. */
const met = new Map<string, number>();

/** Whether this card is still open: false as soon as news that can know it no longer have it. */
export function standsOpen(id: string, askId: string): boolean {
  const now = newest.get(id);
  if (!met.has(askId)) met.set(askId, now?.asks?.includes(askId) ? 0 : Math.max(heardUpTo, now?.number ?? 0));
  if (!now?.asks || now.asks.includes(askId)) {
    if (now?.asks) met.set(askId, 0);
    return true;
  }
  return now.number <= (met.get(askId) ?? 0);
}

/** `standsOpen` for a card on the screen, which hears of it. */
export function useStandsOpen(id: string, askId: string): boolean {
  return useSyncExternalStore(listen, () => standsOpen(id, askId));
}

// What is read anew --------------------------------------------------------------------------------------------------

/** How new each query's last read is, for an answer without a number. */
const begun = new WeakMap<Query, number>();
/** For which news each query was asked again already, so that nothing is asked in circles. */
const asked = new WeakMap<Query, number>();
const waiting = new Map<string, Query>();
let running = 0;

/** The number of the last news about what this answer shows; 0 when there were none. */
function needs({ queryKey, state: { data } }: Query): number {
  if (!isTold(queryKey)) return 0;
  const [kind, id] = [String(queryKey[1]), queryKey[2]];
  const about = typeof id === "string" && id.startsWith("hz-") ? new Set([id, "", ...othersIn(data)]) : [null];
  let need = floor;
  for (const whose of about)
    for (const [part, number] of told.get(whose) ?? []) {
      if (number <= need || !kindsAbout(part).has(kind)) continue;
      if (part !== "looks" || drawsLooks(kind, data)) need = number;
    }
  // A name can stand anywhere in it, also of one it has no id of: “said to Pip”.
  const renamed = kindsAbout("names").has(kind) ? (told.get(null)?.get("names") ?? 0) : 0;
  return Math.max(need, renamed);
}

const hasNumber = (query: Query): number => numberOf(query.state.data) ?? begun.get(query) ?? 0;

/** Read what is on the screen, a few at a time; what is not is read when it opens. */
function readAgain(client: QueryClient, query: Query, need: number): void {
  const reading = query.state.fetchStatus !== "idle";
  if (reading && query.state.data === undefined) return; // its first read can't begin anew: `follow` asks once more
  if (reading && (begun.get(query) ?? 0) >= need) return;
  asked.set(query, need);
  query.invalidate();
  if (!query.isActive()) return;
  waiting.set(query.queryHash, query);
  pump(client);
}

function pump(client: QueryClient): void {
  for (;;) {
    const [query] = [...waiting.values()].sort((a, b) => placeOf(a) - placeOf(b));
    if (!query || (running >= AT_ONCE && placeOf(query) === FIRST.length)) return;
    waiting.delete(query.queryHash);
    running += 1;
    void client.refetchQueries({ predicate: (one) => one === query, type: "active" }).finally(() => {
      running -= 1;
      pump(client);
    });
  }
}

function readOld(client: QueryClient): void {
  const old = client
    .getQueryCache()
    .findAll({ predicate: (query) => query.state.status !== "pending" || query.state.fetchStatus !== "idle" })
    .map((query) => ({ query, need: needs(query) }))
    .filter(({ query, need }) => need > hasNumber(query) && (asked.get(query) ?? 0) < need);
  old.sort((a, b) => placeOf(a.query) - placeOf(b.query));
  for (const { query, need } of old) readAgain(client, query, need);
}

function tellPart(whose: string, part: NewsPart | string, number: number): void {
  for (const each of [whose, null]) {
    const parts = told.get(each) ?? new Map<string, number>();
    parts.set(part, Math.max(number, parts.get(part) ?? 0));
    told.set(each, parts);
  }
}

/**
 * A new look or name is written into the same record as the AI, so its news name the AI as well. When that is as it is
 * shown, only the revision is new, which the next press on the AI needs. The answer stays as old as it is: what else it
 * says, such as a limit, is read anew when the news are about that.
 */
function onlyRevision(client: QueryClient, one: HeinzelNow): boolean {
  if (one.parts.includes("talk")) return false;
  const query = client.getQueryCache().find<Level>({ queryKey: keys.heinzel.level(one.now.session_id), exact: true });
  const shown = query?.state.data;
  const { level, provider = null, model = null } = one.intelligence;
  if (!shown || shown.level !== level || (shown.provider ?? null) !== provider || (shown.model ?? null) !== model)
    return false;
  put(query, (view) => ({ ...view, profile_revision: Math.max(view.profile_revision, one.profile_revision) }));
  return true;
}

/**
 * Another AI came with the news: it stands there at once. True when it was laid: what it runs on is to be read then,
 * also when these news don't name the AI, for the row can be newer than the parts told with it.
 */
function layAi(client: QueryClient, one: HeinzelNow): boolean {
  const { level, provider = null, model = null } = one.intelligence;
  const query = client.getQueryCache().find<Level>({ queryKey: keys.heinzel.level(one.now.session_id), exact: true });
  if (!query?.state.data || one.profile_revision <= query.state.data.profile_revision) return false;
  put(query, (view) => ({ ...view, level, provider, model, profile_revision: one.profile_revision }));
  return true;
}

/** Its own answers go; a page or a chat that still shows it asks hz once more, and hears that nobody is there. */
function forgetOne(client: QueryClient, id: string): void {
  const its = { predicate: ({ queryKey }: Query) => queryKey[0] === "heinzel" && queryKey[2] === id };
  client.removeQueries({ ...its, type: "inactive" });
  void client.resetQueries({ queryKey: keys.heinzel.session(id), exact: true });
}

/** This window deletes it, and says what came of it before it leaves: call the result then. */
export function leaves(client: QueryClient, id: string): () => void {
  leaving.add(id);
  return () => {
    leaving.delete(id);
    if (gone.has(id)) forgetOne(client, id);
    changed();
  };
}

/** Whether this window deletes it and still says what came of it: until then whatever holds that question stays. */
export function useLeaving(id: string | null): boolean {
  return useSyncExternalStore(listen, () => id !== null && leaving.has(id));
}

/** It was deleted for good, here or elsewhere. */
function isGone(client: QueryClient, id: string, number: number): void {
  gone.add(id);
  for (const each of [known, newest, presses]) each.delete(id);
  layOver(client, id);
  tellPart(id, "names", number); // what is said about it among the others
  tellPart(id, "crew", number);
  if (!leaving.has(id)) forgetOne(client, id);
}

/**
 * Everything that was told, from the stream, another window or the answer of a press: into every place at once. `since`:
 * the number it was asked with; 0 says what it is now, and nothing of what came before.
 */
export function takeNews(client: QueryClient, news: HeinzelNews, since = newsNumber()): void {
  if (news.all) {
    // hz can't say what this page missed. Its numbers may begin anew, too.
    forgetNumbers();
    for (const each of [told, newest, met]) each.clear();
    for (const [id, one] of known) known.set(id, { ...one, number: 0 });
    [floor, heardUpTo] = [news.number, news.number];
    for (const query of client.getQueryCache().findAll()) {
      begun.delete(query);
      asked.delete(query);
    }
  } else if (!since) floor = Math.max(floor, news.number);
  // Another window passed these on, and what was told right before them never came here: that is old as well.
  else if (since > newsNumber()) floor = Math.max(floor, since);
  for (const one of news.heinzels ?? []) {
    const id = one.now.session_id;
    const before = known.get(id)?.shown ?? listed(client, id);
    if ((newest.get(id)?.number ?? 0) <= one.number) newest.set(id, one);
    counted(id, one.presses ?? []);
    learn(id, {
      seq: one.now.last_seq,
      number: one.number,
      shown: lookOf(one.now),
      mood: one.now.mood ?? null,
      revision: one.profile_revision,
      row: one.now,
    });
    layOver(client, id);
    const sameAi = onlyRevision(client, one);
    if (!sameAi && layAi(client, one)) tellPart(id, "level", one.number);
    // Only another look: every window has it by now, and reads what else draws it, not all that a change can be about.
    const onlyLook = sameAi && isOnlyLook(one.parts);
    for (const part of one.parts)
      if (part !== "level" || !sameAi) tellPart(id, onlyLook && part === "changes" ? "looks" : part, one.number);
    if (before && !sameLook(before, { ...one.now, name: before.name, state: before.state }))
      tellPart(id, "looks", one.number);
    if (before && (before.name !== one.now.name || before.state !== one.now.state)) {
      tellPart(id, "names", one.number);
      void client.invalidateQueries({ queryKey: keys.ui.widgets });
    }
  }
  for (const id of news.gone ?? []) isGone(client, id, news.number);
  for (const part of news.shared ?? []) tellPart("", part, news.number);
  heardUpTo = Math.max(heardUpTo, news.number);
  readOld(client);
  changed();
}

const listed = (client: QueryClient, id: string): Row | undefined =>
  client.getQueryData<List>(keys.heinzel.sessions)?.sessions?.find((one) => one.session_id === id);

/**
 * Read all that is on the screen about any Heinzel, or about these, for an hz that can't say what changed. `known`: what
 * it has just answered. What is read already began before the change, so it is read once more.
 */
export async function readEverything(
  client: QueryClient,
  ids?: readonly string[],
  known: readonly QueryKey[] = [],
): Promise<void> {
  const said = new Set(known.map((key) => hashKey(key)));
  const about = ({ queryHash, queryKey }: Query) => {
    const id = queryKey[2];
    const others = ids && typeof id === "string" && id.startsWith("hz-") && !ids.includes(id);
    return isTold(queryKey) && !said.has(queryHash) && !others;
  };
  const first = client.getQueryCache().findAll({
    fetchStatus: "fetching",
    predicate: (query) => query.state.data === undefined && query.isActive() && about(query),
  });
  if (first.length) await client.cancelQueries({ predicate: (query) => first.includes(query) });
  await client.invalidateQueries({ predicate: about });
}

/**
 * Watch what comes. An answer that is older than the news about it is asked for once more; one that shows a Heinzel anew
 * is laid over the others; and `ahead` is called for one that knows of more than was told here.
 */
export function followAnswers(client: QueryClient, ahead: () => void): () => void {
  return client.getQueryCache().subscribe((event) => {
    if (event.type !== "updated") return;
    const { query, action } = event;
    if (action.type === "fetch") begun.set(query, Math.max(floor, heardUpTo));
    // A press ended a read, for what it had read could be from before. Then what the news asked for is still to be read.
    if (action.type === "setState" && action.state.fetchStatus === "idle") {
      setTimeout(() => {
        const need = needs(query);
        if (need <= hasNumber(query) || query.state.fetchStatus !== "idle") return;
        readAgain(client, query, need);
      });
    }
    if (action.type !== "success" || action.manual) return;
    const [area, kind] = query.queryKey;
    if (area === "heinzel" && kind === "sessions") {
      for (const { session_id } of (query.state.data as List).sessions ?? []) layOver(client, session_id);
    } else if (area === "heinzel" && kind === "session") layOver(client, (query.state.data as Snapshot).session_id);
    if ((numberOf(query.state.data) ?? 0) > newsNumber()) ahead();
    const need = needs(query);
    if (need > hasNumber(query) && (asked.get(query) ?? 0) < need) readAgain(client, query, need);
  });
}
