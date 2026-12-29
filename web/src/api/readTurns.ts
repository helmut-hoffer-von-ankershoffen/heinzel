// A browser opens six connections to one hz, for all its windows together. On a slow line forty first reads take all of
// them, and a press, an answer or the stream of news waits until they are through. So only a few reads go at a time, in
// all windows of this browser, and the connections beside them are free for what the person does.
//
// Nobody waits for a read that is slow by itself, such as a calendar far away: it gives its turn on after a while.

/** Three reads, the stream of news and an answer that is being written: the sixth connection is for a press. */
const AT_ONCE = 3;
/** A read keeps its turn at least so long, and on a slow line three times as long as the quickest of the last ones. */
const KEEPS_MS = 1_000;
const KEEPS_MOST_MS = 9_000;
/** As long as nothing is known of the line. */
const UNKNOWN_MS = 1_000;
const REMEMBERS = 8;
/** Another window that has stopped with a turn in its hands holds nobody up for longer. */
const WAITS_FOR_WINDOWS_MS = 3_000;
const ALONE_MS = 30_000;
const LOOKS_MS = 50;

/** What the person looks at comes before what stands around it: the conversation, its cards and its Undo. */
const FIRST = [
  ...["session", "sessions", "jobs", "changes", "news"].map((kind) => `/api/heinzel/${kind}`),
  // The menu and the name in it: without them the whole window looks as if it had not opened.
  ...["/api/system/ui/navigation", "/api/system/ui/views", "/api/system/config/show", "/api/system/expert"],
  "/api/org/show",
];
const LATER = ["/api/org/", "/api/system/doctor", "/api/system/plugin", "/api/ui/", "/api/auto-update"];

/** Whether hz is there at all: the start picture and the splash wait for nothing else. */
const AT_ANY_TIME = "/api/lifecycle";

type Waiting = { rank: number; go: () => void };
let running = 0;
let epoch = 0;
const waiting: Waiting[] = [];
const took: number[] = [];
/** Until then the other windows are not asked: one of them did not give its turn back. */
let aloneUntil = 0;

const rankOf = (path: string) =>
  FIRST.includes(path)
    ? 0
    : LATER.some((begin) => path.startsWith(begin))
      ? 2
      : path.startsWith("/api/heinzel/")
        ? 1
        : 1.5;

const keeps = () =>
  took.length ? Math.min(KEEPS_MOST_MS, Math.max(KEEPS_MS, 3 * Math.min(...took))) : KEEPS_MS + UNKNOWN_MS;

function next(): void {
  while (running < AT_ONCE && waiting.length) {
    running += 1;
    waiting.shift()?.go();
  }
}

/** A turn among the reads of this window; false when the read was given up before. */
function ownTurn(rank: number, signal: AbortSignal): Promise<boolean> | true {
  if (running < AT_ONCE) {
    running += 1;
    return true;
  }
  return new Promise((resolve) => {
    const one: Waiting = {
      rank,
      go: () => {
        signal.removeEventListener("abort", stop);
        resolve(true);
      },
    };
    const stop = () => {
      const at = waiting.indexOf(one);
      if (at < 0) return;
      waiting.splice(at, 1);
      resolve(false);
    };
    signal.addEventListener("abort", stop, { once: true });
    const before = waiting.findIndex((other) => other.rank > rank);
    waiting.splice(before < 0 ? waiting.length : before, 0, one);
  });
}

type Turn = (() => void) | null;

function take(name: string, options: LockOptions): Promise<Turn> {
  return new Promise((resolve) => {
    navigator.locks
      .request(name, options, (lock) => (lock ? new Promise<void>((letGo) => resolve(letGo)) : resolve(null)))
      .catch(() => resolve(null));
  });
}
const LANES = Array.from({ length: AT_ONCE }, (_, each) => `hz.read.${each}`);

async function freeLane(): Promise<Turn> {
  for (const lane of LANES) {
    const free = await take(lane, { ifAvailable: true });
    if (free) return free;
  }
  return null;
}

/** Stand in line at every lane; the first one that is free counts, and the others are left. */
async function firstLane(signal: AbortSignal): Promise<Turn> {
  const found = new AbortController();
  const each = LANES.map(async (lane) => {
    const turn = await take(lane, { signal: AbortSignal.any([signal, found.signal]) });
    if (turn && found.signal.aborted)
      turn(); // two came free at once
    else if (turn) {
      found.abort();
      return turn;
    }
    throw new Error("no turn");
  });
  return Promise.any(each).catch(() => null);
}

/** One of the turns all windows share. What it gives back lets it go; null where nobody has to be asked. What the
 * person looks at stands in line; the rest only looks whether a turn is free, so in every window it comes after that. */
async function sharedTurn(signal: AbortSignal, first: boolean): Promise<Turn> {
  if (!navigator.locks || Date.now() < aloneUntil) return null;
  const free = await freeLane();
  if (free) return free;
  const until = Date.now() + Math.max(WAITS_FOR_WINDOWS_MS, 2 * keeps());
  if (first) {
    const late = AbortSignal.timeout(until - Date.now());
    const turn = await firstLane(AbortSignal.any([signal, late]));
    if (turn || signal.aborted) return turn;
  } else
    while (Date.now() < until && !signal.aborted) {
      await new Promise((done) => setTimeout(done, LOOKS_MS));
      const turn = await freeLane();
      if (turn) return turn;
    }
  if (!signal.aborted) aloneUntil = Date.now() + ALONE_MS;
  return null;
}

/** The page begins anew: nothing is on its way, and nothing is known of the line. */
export function forgetTurns(): void {
  epoch += 1;
  [running, aloneUntil] = [0, 0];
  waiting.length = 0;
  took.length = 0;
}

/** `fetch` for a read of hz, in its turn. What is no read, or goes elsewhere, goes at once. */
export async function readInTurn(request: Request, go = () => globalThis.fetch(request)): Promise<Response> {
  const { pathname, origin } = new URL(request.url);
  if (request.method !== "GET" || origin !== window.location.origin || !pathname.startsWith("/api/")) return go();
  if (pathname === AT_ANY_TIME) return go();
  const rank = rankOf(pathname);
  const together = (navigator.locks as LockManager | undefined) !== undefined;
  // Where the windows share their turns, what the person looks at does not stand behind the rest of its own window.
  const counts = !(together && rank === 0 && Date.now() >= aloneUntil);
  const mine = counts ? ownTurn(rank, request.signal) : true;
  if (mine !== true && !(await mine)) throw request.signal.reason;
  let letGo: (() => void) | null = null;
  let over = false;
  const since = epoch;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const end = () => {
    if (over) return;
    over = true;
    clearTimeout(timer);
    letGo?.();
    if (since !== epoch || !counts) return;
    running -= 1;
    next();
  };
  try {
    if (together) letGo = await sharedTurn(request.signal, rank === 0);
    request.signal.throwIfAborted();
    const began = performance.now();
    timer = setTimeout(end, keeps());
    const response = await go();
    took.push(performance.now() - began);
    if (took.length > REMEMBERS) took.shift();
    return response;
  } finally {
    end();
  }
}
