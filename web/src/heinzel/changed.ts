// "This Heinzel changed": what every press and every answer that can change a Heinzel calls. hz tells each change to all
// windows by itself (`news.ts`), so mostly there is nothing left to do: this only makes sure that the news of the press
// have come, and asks for them when they have not. An hz that tells nothing yet is read anew instead.
import type { QueryClient, QueryKey } from "@tanstack/react-query";
import { api, type SchemaSessionSnapshot, unwrap } from "@/api/client";
import { answers } from "@/api/numbers";
import { subscribeAuthority } from "@/api/token";
import type { HeinzelsHeard } from "@/notifications/useNoticeStream";
import {
  followAnswers,
  forgetNews,
  hasCome,
  knows,
  newsNumber,
  readEverything,
  saysCounted,
  takeNews,
  takeSnapshot,
} from "./news";

/** How long the news of a press may take over the stream before they are asked for. */
const SOON_MS = 250;
/** An answer knew more than this window has heard: so long later the news of it must have come, too. */
const LATER_MS = 1_000;

/** What hz answered to a press, at once wherever it stands; a late answer to an older press changes nothing. */
export const heinzelIs = (client: QueryClient, now: SchemaSessionSnapshot): void => takeSnapshot(client, now);

let asking: Promise<boolean> | null = null;
/** Ask hz for all that this window has not heard; whether it could say. */
function askForNews(client: QueryClient): Promise<boolean> {
  const since = newsNumber();
  asking ??= unwrap(api.GET("/heinzel/news", { params: { query: { since } } }))
    .then(
      (news) => {
        takeNews(client, news, since);
        return true;
      },
      () => false,
    )
    .finally(() => {
      asking = null;
    });
  return asking;
}

/** All that has changed until now is here afterwards, as soon as this is true; false when hz can't say what changed. */
async function hear(client: QueryClient, there: () => boolean): Promise<boolean> {
  if (await hasCome(there, SOON_MS)) return true;
  if (asking) await asking; // it may have been asked before this change
  return there() || askForNews(client);
}

/**
 * Whether hz has counted this press, whose answer was lost on the way: the news say so by themselves, or when hz is asked.
 * A window that has just opened has heard none yet, and none may be on its way to it.
 */
export async function wasCounted(client: QueryClient, id: string, request: string): Promise<boolean> {
  const there = () => saysCounted(id, request);
  await hear(client, there);
  return there();
}

type Told = { ids: string[] | null };
/** One for the page: it never hears itself. The words in it are ids, and what they mean is read with one's own key. */
let windows: BroadcastChannel | null | undefined;
function otherWindows(): BroadcastChannel | null {
  if (windows === undefined)
    windows = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("hz.heinzel");
  return windows;
}

/** For a change that this window has read already. While hz tells the windows itself, they need no word from here. */
export function tellOtherWindows(ids?: readonly string[]): void {
  if (!answers().most) otherWindows()?.postMessage({ ids: ids ? [...ids] : null } satisfies Told);
}

/**
 * A press or an answer may have changed a Heinzel. `ids`: which ones, where that is known; the answer of a chat or a
 * card can have changed any. `known`: what hz has just answered, and need not be asked for.
 */
export async function heinzelChanged(
  client: QueryClient,
  ids?: readonly string[],
  known: readonly QueryKey[] = [],
): Promise<void> {
  tellOtherWindows(ids);
  const { most } = answers(); // the answer of the press says up to where it has told
  const before = newsNumber();
  // An answer that came in pieces began before the change, so its number says nothing: then something new has to come.
  if (most && (await hear(client, () => newsNumber() >= most && (ids !== undefined || newsNumber() > before)))) return;
  await readEverything(client, ids, known);
}

/** An answer of its chat has ended with this entry of its record, and may have changed this Heinzel and any other. */
export async function heinzelAnswered(client: QueryClient, id: string, seq: number): Promise<void> {
  tellOtherWindows();
  if (answers().most && (await hear(client, () => knows(id, seq)))) return;
  await readEverything(client);
}

/** Keeps every place true for as long as the app is open: takes the news, and finds out when some are missing. */
export function followHeinzels(client: QueryClient): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const missing = () => {
    timer = undefined;
    if (newsNumber() < answers().most) void askForNews(client);
  };
  const stop = followAnswers(client, () => {
    timer ??= setTimeout(missing, LATER_MS);
  });
  const heard = ({ detail }: CustomEvent<HeinzelsHeard>) => {
    if (detail) takeNews(client, detail.news, detail.since);
    else void askForNews(client);
  };
  window.addEventListener("hz:heinzels", heard as EventListener);
  const channel = otherWindows();
  const other = ({ data }: MessageEvent<Told>) => void readEverything(client, data.ids ?? undefined);
  channel?.addEventListener("message", other);
  const stay = subscribeAuthority(forgetNews); // what one sign-in has heard is not for the next one
  return () => {
    stop();
    stay();
    clearTimeout(timer);
    window.removeEventListener("hz:heinzels", heard as EventListener);
    channel?.removeEventListener("message", other);
    forgetNews();
  };
}
