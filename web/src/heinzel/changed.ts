// "This Heinzel changed": the one place that knows what then has to be read anew. Its name, its look and how it is stand
// in two answers of hz, the list of all Heinzels (the footer, the switcher, the week) and the one of itself (its page,
// its chat), so a press that reads only one of them leaves the other as it was. Every press and every answer that can
// change a Heinzel calls `heinzelChanged`; the other windows of this browser hear of it.
//
// What changed it elsewhere (another device, another Heinzel, the CLI, an MCP client) hz says on its notice stream within
// a second or two. What was missed comes with the list, which is read every half minute and when the person comes back:
// `followHeinzels` compares the two, by their place in its record.
import type { Query, QueryClient, QueryKey } from "@tanstack/react-query";
import { hashKey } from "@tanstack/react-query";
import type { SchemaSessionSnapshot } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { appearanceLook } from "@/heinzel/look";

type Snapshot = SchemaSessionSnapshot;
type List = components["schemas"]["SessionList"];
type Shown = Pick<Snapshot, "name" | "appearance" | "state">;

/** Which kind of answer a key is for: `["heinzel", "jobs", ID]` is one of "jobs". */
const kindsOf = (some: readonly QueryKey[]) => new Set(some.map(([, kind]) => kind));
const ITSELF = kindsOf([keys.heinzel.sessions, keys.heinzel.session("")]);
/** What else stands about one Heinzel where it can be changed: its jobs, words, access and AI, and what was changed. */
const ABOUT = kindsOf([
  keys.heinzel.jobs(""),
  keys.heinzel.jobRuns.all(""),
  keys.heinzel.changes(""),
  keys.heinzel.ownSchedule(""),
  keys.heinzel.level(""),
  keys.heinzel.chatModel(""),
  keys.heinzel.profileProposal(""),
  keys.heinzel.life(""),
  keys.heinzel.notes.all, // its page among the notes has its tags
  keys.heinzel.mind(""),
  keys.heinzel.todo(""),
  keys.heinzel.topics.all, // which ones it follows
  keys.heinzel.dataRights.all(""),
  keys.heinzel.givenFolders(""),
  keys.heinzel.alertRights(""),
  keys.heinzel.skills.all, // which ones are off for it
  keys.heinzel.toolPlaces.all,
  keys.heinzel.coming(0), // the week, with the times of its jobs
]);
/** What names or draws any Heinzel, beside what it is about: read anew when one has another name, look or state. */
const NAMES = kindsOf([
  keys.heinzel.changes(""),
  keys.heinzel.crewNet(null, null, ""),
  keys.heinzel.crewTalk("", null, 0),
  keys.heinzel.crewMessages("", 0, ""),
  keys.heinzel.topics.all,
  keys.heinzel.alerts,
  keys.heinzel.artifacts,
  keys.heinzel.coming(0),
  keys.heinzel.notes.all,
]);

const isFor = ({ queryKey: [area, kind, id] }: Query, kinds: ReadonlySet<unknown>, ids?: readonly string[]) =>
  area === "heinzel" &&
  kinds.has(kind) &&
  (!ids || typeof id !== "string" || !id.startsWith("hz-") || ids.includes(id));

/** Its name, look and state, the same text for the same ones whoever wrote them down. */
const shownOf = ({ name, appearance, state }: Shown): string => {
  const { accessories = [], ...look } = appearanceLook(appearance);
  return JSON.stringify([name, state, look, accessories]);
};

const listed = (client: QueryClient, id: string) =>
  client.getQueryData<List>(keys.heinzel.sessions)?.sessions?.find((one) => one.session_id === id);

/** The row of the list as its own answer says it, when that is the newer of the two. */
function intoList(client: QueryClient, now: Snapshot): void {
  const row = listed(client, now.session_id);
  if (!row || row.last_seq >= now.last_seq || shownOf(row) === shownOf(now)) return;
  const { name, appearance, state, last_seq } = now;
  client.setQueryData<List>(
    keys.heinzel.sessions,
    (list) =>
      list && {
        ...list,
        sessions: list.sessions?.map((one) => (one === row ? { ...one, name, appearance, state, last_seq } : one)),
      },
  );
}

/** What hz answered to a press, at once wherever it stands; a late answer to an older press changes nothing. */
export function heinzelIs(client: QueryClient, now: Snapshot): void {
  client.setQueryData<Snapshot>(keys.heinzel.session(now.session_id), (shown) =>
    shown && shown.last_seq > now.last_seq ? shown : now,
  );
  intoList(client, now);
}

/** Reads anew what is on the screen; what is not is read when it opens. */
async function readAnew(client: QueryClient, ids?: readonly string[], known: readonly QueryKey[] = []) {
  const said = new Set(known.map((key) => hashKey(key)));
  const which = (kinds: ReadonlySet<unknown>, query: Query) => isFor(query, kinds, ids) && !said.has(query.queryHash);
  // A read that began before the change brings how it was. All but the very first one are begun anew by themselves.
  const first = client.getQueryCache().findAll({
    fetchStatus: "fetching",
    predicate: (query) => query.state.data === undefined && query.isActive() && which(ITSELF, query),
  });
  if (first.length > 0) await client.cancelQueries({ predicate: (query) => first.includes(query) });
  // Its name and look go first: a browser asks hz for six things at once, and the others can wait.
  const itself = client.invalidateQueries({ predicate: (query) => which(ITSELF, query) });
  const about = client.invalidateQueries({ predicate: (query) => which(ABOUT, query) });
  await Promise.all([itself, about]);
}

type Told = { ids: string[] | null };
/** One for the page: it never hears itself. The words in it are ids, and what they mean is read with one's own key. */
let windows: BroadcastChannel | null | undefined;
function otherWindows(): BroadcastChannel | null {
  if (windows === undefined)
    windows = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("hz.heinzel");
  return windows;
}

/** For a change that this window has read already. */
export const tellOtherWindows = (ids?: readonly string[]): void =>
  otherWindows()?.postMessage({ ids: ids ? [...ids] : null } satisfies Told);

/**
 * A press or an answer may have changed a Heinzel. `ids`: which ones, where that is known; the answer of a chat or a
 * card can have changed any. `known`: what hz has just answered, and need not be asked for.
 */
export function heinzelChanged(
  client: QueryClient,
  ids?: readonly string[],
  known: readonly QueryKey[] = [],
): Promise<void> {
  tellOtherWindows(ids);
  return readAnew(client, ids, known);
}

/** Keeps every place true for as long as the app is open: hears the other windows, and compares what comes with the list. */
export function followHeinzels(client: QueryClient): () => void {
  /** How each one was in the list before this one. */
  let was: ReadonlyMap<string, string> | null = null;
  /** Up to which place in its record each one's own answer was asked for already, so that nothing is asked in circles. */
  const asked = new Map<string, number>();
  const own = (id: string) =>
    client.getQueryCache().find<Snapshot>({ queryKey: keys.heinzel.session(id), exact: true });

  /** Its own answer is older than the list, and shows something else. What is being read is looked at when it is there. */
  const behind = (id: string, again: boolean) => {
    const [row, query] = [listed(client, id), own(id)];
    const shown = query?.state.data;
    if (!row || !query || !shown || row.last_seq <= shown.last_seq || shownOf(row) === shownOf(shown)) return;
    if (query.state.fetchStatus !== "idle" || (!again && (asked.get(id) ?? 0) >= row.last_seq)) return;
    asked.set(id, row.last_seq);
    // Also while its page is closed: it would open with the look of before.
    if (query.options.queryFn) void client.refetchQueries({ queryKey: keys.heinzel.session(id), exact: true });
    void client.invalidateQueries({ predicate: (each) => isFor(each, ABOUT, [id]) });
  };

  const comes = (list: List) => {
    const rows = list.sessions ?? [];
    const now = new Map(rows.map((row) => [row.session_id, shownOf(row)]));
    const before = was;
    was = now;
    for (const row of rows) {
      const shown = own(row.session_id)?.state.data;
      if (shown && shown.last_seq > row.last_seq) intoList(client, shown);
      else behind(row.session_id, true);
    }
    if (!before || rows.every((row) => before.get(row.session_id) === now.get(row.session_id))) return;
    void client.invalidateQueries({ predicate: (query) => isFor(query, NAMES) });
    void client.invalidateQueries({ queryKey: keys.ui.widgets });
  };

  const stop = client.getQueryCache().subscribe((event) => {
    if (event.type !== "updated" || event.action.type !== "success") return;
    const { queryKey, state } = event.query;
    if (state.data === undefined || queryKey[0] !== "heinzel") return;
    if (queryKey[1] === "sessions") return comes(state.data as List);
    if (queryKey[1] !== "session" || queryKey.length !== 3) return;
    const shown = state.data as Snapshot;
    intoList(client, shown);
    behind(shown.session_id, false);
  });
  /** What hz said last. The first word of the first stream is no change: all was read a moment ago. */
  let mark: string | null = null;
  const said = ({ detail }: CustomEvent<string>) => {
    if (mark !== null && mark !== detail) void readAnew(client);
    mark = detail;
  };
  window.addEventListener("hz:heinzels", said as EventListener);
  const hear = ({ data }: MessageEvent<Told>) => void readAnew(client, data.ids ?? undefined);
  const channel = otherWindows();
  channel?.addEventListener("message", hear);
  // A window beside another one is never out of sight: that the person turned to it is all there is to go by.
  const back = () =>
    void client.refetchQueries({ queryKey: keys.heinzel.sessions, type: "active" }, { cancelRefetch: false });
  window.addEventListener("focus", back);
  return () => {
    stop();
    channel?.removeEventListener("message", hear);
    window.removeEventListener("hz:heinzels", said as EventListener);
    window.removeEventListener("focus", back);
  };
}
