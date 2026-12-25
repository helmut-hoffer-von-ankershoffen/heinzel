// One round of reading again, for a pull at the page's top and for "Refresh": who asked sees that it runs, and one at a
// time. It only reads. What cannot be read stays as it was, and the round says so once.
import type { Query, QueryCache, QueryClient } from "@tanstack/react-query";
import { useQueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { askAfresh } from "@/api/afresh";
import { keys } from "@/api/keys";
import { readByPage } from "./pageReads";
import { shownRead } from "./refreshFeedback";

/** The sign stands at least this long, or nobody saw that something happened. */
export const LEAST_MS = 400;
/** And at most this long: what takes longer goes on behind it. */
export const MOST_MS = 10_000;

/** `pull`: what the page shows. `menu`: everything on the screen, as the header's Refresh always did. */
export type By = "pull" | "menu";
export type Round = {
  stage: "rest" | "reading" | "new" | "slow" | "part" | "none";
  by: By;
  /** Counts the rounds, so the same end twice is told twice. */
  count: number;
};

const REST: Round = { stage: "rest", by: "menu", count: 0 };

/** Every client of one app shares its answers, and so its round. */
const rounds = new WeakMap<QueryCache, ReturnType<typeof newRound>>();
function newRound() {
  let now = REST;
  const listeners = new Set<() => void>();
  return {
    /** Until its reads are done. The sign may stand a little longer; who asks again by then gets a new round. */
    runs: false,
    now: () => now,
    tell: (next: Round) => {
      now = next;
      for (const listener of listeners) listener();
    },
    listen: (listener: () => void) => {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
  };
}
function roundOf(client: QueryClient) {
  const cache = client.getQueryCache();
  const round = rounds.get(cache) ?? newRound();
  rounds.set(cache, round);
  return round;
}

const sleep = (ms: number) => new Promise<"slow">((done) => setTimeout(done, ms, "slow"));

/** Read again what is shown; nothing while a round runs. Settles when its sign goes. */
export async function readAgain(client: QueryClient, by: By): Promise<void> {
  const round = roundOf(client);
  if (round.runs) return;
  round.runs = true;
  const count = round.now().count + 1;
  round.tell({ stage: "reading", by, count });
  const shown = sleep(LEAST_MS);
  const asked = client.getQueryCache().findAll({
    type: "active",
    predicate: (query) => shownRead(query) && (by === "menu" || readByPage(query)),
  });
  const failures = new Map(asked.map((query) => [query, query.state.errorUpdateCount]));
  const unread = (query: Query) =>
    query.state.errorUpdateCount > (failures.get(query) ?? 0) || query.state.fetchStatus === "paused";
  const over = askAfresh();
  const end = await Promise.race([read(client, by, new Set(asked)), sleep(MOST_MS)]);
  over(); // what is asked from now on is an ordinary read again
  round.runs = false;
  const failed = asked.filter(unread).length;
  await shown;
  if (round.now().count !== count) return; // another round stands there by now
  const well = end === "slow" ? "slow" : "new";
  const stage = failed === 0 ? well : failed === asked.length ? "none" : "part";
  round.tell({ stage, by, count });
}

async function read(client: QueryClient, by: By, asked: Set<Query>): Promise<void> {
  // Abort reads still in flight first, so an older response can never land after the refetch and overwrite it.
  const predicate = (query: Query) => asked.has(query);
  await Promise.all([
    client.cancelQueries({ queryKey: keys.org.calendars, predicate }),
    client.cancelQueries({ queryKey: keys.org.agenda, exact: true, predicate }),
  ]);
  // What no screen shows now is read again when one does.
  if (by === "menu") await client.invalidateQueries({ refetchType: "none" });
  await client.refetchQueries({ predicate });
}

/** The round as it stands, for the sign and the words. */
export function useRound(): Round {
  const round = roundOf(useQueryClient());
  return useSyncExternalStore(round.listen, round.now);
}
