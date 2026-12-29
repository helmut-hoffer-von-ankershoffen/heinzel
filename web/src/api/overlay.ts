// What a press puts into the answers this page keeps: at once what was chosen, over whatever is read meanwhile, and then
// what hz answered. Used through `usePress` (`heinzel/press.ts`), which knows when each of them comes and goes.
import { hashKey, type QueryClient, type QueryKey } from "@tanstack/react-query";

/** What hz answered to a press stands where it is read, and a read that began before the press can't come after it. */
export async function takeIn<T>(client: QueryClient, queryKey: QueryKey, now: T): Promise<void> {
  await client.cancelQueries({ queryKey, exact: true });
  client.setQueryData(queryKey, now as object);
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

const put = (client: QueryClient, queryKey: QueryKey, data: unknown, updatedAt: number) =>
  client.setQueryData(queryKey, data as object, { updatedAt });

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
      put(client, queryKey, shown, updatedAt);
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
