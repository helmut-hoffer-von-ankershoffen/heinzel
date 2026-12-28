// One way for every choice about a Heinzel: it shows at once, hz hears of one after the other, and the last one counts.
// While one is on its way only the newest of the same part waits behind it, so ten quick presses are two calls and end
// on the tenth. What a press chose lies over what this page reads until hz has answered: a read from before it can't
// bring the old one back. If hz refuses it, what stands comes up again, and the page says hz's own reason.
import {
  hashKey,
  type QueryClient,
  type QueryKey,
  type UseMutationResult,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiError } from "@/api/client";
import { heinzelChanged } from "@/heinzel/changed";
import { t } from "@/i18n";
import { type HeinzelNews, takeNews } from "./news";

/** After so long without an answer the page says that it is still saving. */
export const SLOW_MS = 1_000;

/** hz's own sentence; for anything that is not hz's answer, words that fit every failure. */
export const reasonOf = (error: unknown): string =>
  error instanceof ApiError && !/^HTTP \d+$/.test(error.message)
    ? `${error.message.replace(/[.!]?$/, "")}.`
    : t("jobs.noAnswer");

// What hz answered ---------------------------------------------------------------------------------------------------

/** What hz answered to a press stands where it is read, and a read that began before the press can't come after it. */
export async function takeIn<T>(client: QueryClient, queryKey: QueryKey, now: T): Promise<void> {
  await client.cancelQueries({ queryKey, exact: true });
  client.setQueryData(queryKey, now as object);
}

/** The Heinzels that a press changed, whole, as its answer has them; what else is about them is read anew. */
export function tookNews(
  client: QueryClient,
  news: HeinzelNews | null | undefined,
  ids: readonly string[],
  known: readonly QueryKey[] = [],
): Promise<void> {
  if (news) takeNews(client, news);
  return heinzelChanged(
    client,
    [...new Set([...ids, ...(news?.heinzels ?? []).map((one) => one.now.session_id)])],
    known,
  );
}

/** What a press did to answers hz did not send again: they are right until they are read anew. One that is read for the
 * first time goes on: there is nothing yet to put it in. */
export async function takeInAll<T>(client: QueryClient, under: QueryKey, change: (data: T) => T): Promise<void> {
  await client.cancelQueries({ queryKey: under, predicate: ({ state }) => state.data !== undefined });
  client.setQueriesData<T>({ queryKey: under }, (data) => data && change(data));
}

// What is shown until then -------------------------------------------------------------------------------------------

type Lay = (data: unknown) => unknown;
/** What hz said last, and the choices that lie over it, the newest on top. */
type Open = { said: unknown; lays: { lay: Lay }[]; draw: () => void; stop: () => void };
const over = new WeakMap<QueryClient, Map<string, Open>>();

function opened(client: QueryClient, queryKey: QueryKey): Open {
  const cache = client.getQueryCache();
  const hash = hashKey(queryKey);
  let ours = false;
  const open: Open = {
    said: client.getQueryData(queryKey),
    lays: [],
    draw: () => {
      const query = cache.get(hash);
      if (!query || open.said === undefined) return;
      const { dataUpdatedAt: updatedAt, isInvalidated } = query.state;
      const shown = open.lays.reduce<unknown>((data, one) => one.lay(data), open.said);
      ours = true;
      client.setQueryData(queryKey, shown as object, { updatedAt });
      ours = false;
      if (isInvalidated) query.invalidate(); // it is as old as it was
    },
    stop: cache.subscribe((event) => {
      if (ours || event.type !== "updated" || event.query.queryHash !== hash || event.action.type !== "success") return;
      open.said = event.query.state.data;
      open.draw();
    }),
  };
  return open;
}

/** Lays a choice over what is read under this key, whatever is read meanwhile; what it gives back takes it off again. */
export function layOver<T>(client: QueryClient, queryKey: QueryKey, lay: (data: T) => T): () => void {
  const hash = hashKey(queryKey);
  const all = over.get(client) ?? new Map<string, Open>();
  over.set(client, all);
  const open = all.get(hash) ?? opened(client, queryKey);
  all.set(hash, open);
  const one = { lay: lay as Lay };
  open.lays.push(one);
  open.draw();
  return () => {
    if (!open.lays.includes(one)) return;
    open.lays = open.lays.filter((each) => each !== one);
    open.draw();
    if (open.lays.length > 0) return;
    open.stop();
    all.delete(hash);
  };
}

/** The same for every answer under a key, such as each list of one kind that is shown somewhere. */
export function layOverAll<T>(client: QueryClient, under: QueryKey, lay: (data: T) => T): () => void {
  const off = client
    .getQueryCache()
    .findAll({ queryKey: under })
    .map(({ queryKey }) => layOver(client, queryKey, lay));
  return () => {
    for (const each of off) each();
  };
}

// One after the other ------------------------------------------------------------------------------------------------

type Waiting = {
  part: string;
  send: () => Promise<unknown>;
  answer: Promise<unknown>;
  done: (answer: unknown) => void;
  failed: (error: unknown) => void;
};
type Line = { busy: boolean; waiting: Waiting[] };
const lines = new WeakMap<QueryClient, Map<string, Line>>();

async function work(line: Line): Promise<void> {
  if (line.busy) return;
  line.busy = true;
  for (let next = line.waiting.shift(); next; next = line.waiting.shift())
    await next.send().then(next.done, next.failed);
  line.busy = false;
}

/** Sends it once those before it are answered. One that still waits for the same part gives way, and gets its answer. */
export function inLine<A>(client: QueryClient, id: string, part: string, send: () => Promise<A>): Promise<A> {
  const all = lines.get(client) ?? new Map<string, Line>();
  lines.set(client, all);
  const line = all.get(id) ?? { busy: false, waiting: [] };
  all.set(id, line);
  const at = line.waiting.findIndex((one) => one.part === part);
  const [same] = at < 0 ? [] : line.waiting.splice(at, 1);
  if (same) {
    line.waiting.push({ ...same, send }); // behind all others: the last press counts, also over one with more parts
    return same.answer as Promise<A>;
  }
  let answered: Pick<Waiting, "done" | "failed"> | undefined;
  const answer = new Promise<unknown>((done, failed) => {
    answered = { done, failed };
  });
  if (answered) line.waiting.push({ part, send, answer, ...answered });
  void work(line);
  return answer as Promise<A>;
}

// The press ----------------------------------------------------------------------------------------------------------

export type Press<A, V> = {
  send: (value: V) => Promise<A>;
  /** Shows it at once, and gives back what takes it off again. */
  shows?: (value: V) => (() => void) | undefined;
  /** Puts what hz answered where it is read, before the next one goes out; reads it starts are not waited for. */
  takes?: (answer: A, value: V) => unknown;
  /** hz refused it, or did not answer: what stands now has to be read. */
  refused?: (error: Error, value: V) => unknown;
};

/**
 * A choice about the Heinzel `id`; "" for one that is about no single one. Of the same `part` the last press wins.
 * `slow`: hz has not answered for a second. It goes on when the page that pressed is left.
 */
export function usePress<A, V>(
  id: string,
  part: string | ((value: V) => string),
  { send, shows, takes, refused }: Press<A, V>,
): UseMutationResult<A, Error, V> & { slow: boolean } {
  const client = useQueryClient();
  /** Only for the one that is sent: those that gave way have nothing of their own to take in. */
  const sent = async (value: V): Promise<A> => {
    try {
      const answer = await send(value);
      await takes?.(answer, value);
      return answer;
    } catch (error) {
      void refused?.(error as Error, value);
      throw error;
    }
  };
  const press = useMutation<A, Error, V, (() => void) | undefined>({
    // hz is on this computer or beside it: a browser that thinks it is offline is no reason to wait.
    networkMode: "always",
    onMutate: (value) => shows?.(value),
    mutationFn: (value) => inLine(client, id, typeof part === "string" ? part : part(value), () => sent(value)),
    onSettled: (_answer, _error, _value, off) => off?.(),
  });
  const [slow, setSlow] = useState(false);
  const { isPending } = press;
  useEffect(() => {
    if (!isPending) return setSlow(false);
    const timer = setTimeout(() => setSlow(true), SLOW_MS);
    return () => clearTimeout(timer);
  }, [isPending]);
  return { ...press, slow: slow && isPending };
}
