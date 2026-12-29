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

/** What the person looks at comes before what stands around it. */
const FIRST = ["/api/heinzel/session", "/api/heinzel/sessions", "/api/heinzel/jobs", "/api/heinzel/news"];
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

/** One of the turns all windows share. What it gives back lets it go; null where nobody has to be asked. */
async function sharedTurn(signal: AbortSignal): Promise<(() => void) | null> {
  const locks = navigator.locks as LockManager | undefined;
  if (!locks || Date.now() < aloneUntil) return null;
  const take = (name: string, options: LockOptions) =>
    new Promise<(() => void) | null>((resolve) => {
      locks
        .request(name, options, (lock) => {
          if (!lock) return resolve(null);
          return new Promise<void>((letGo) => resolve(letGo));
        })
        .catch(() => resolve(null));
    });
  for (let each = 0; each < AT_ONCE; each += 1) {
    const free = await take(`hz.read.${each}`, { ifAvailable: true });
    if (free) return free;
  }
  const late = AbortSignal.timeout(WAITS_FOR_WINDOWS_MS);
  const one = await take(`hz.read.${Math.floor(Math.random() * AT_ONCE)}`, { signal: AbortSignal.any([signal, late]) });
  if (!one && late.aborted) aloneUntil = Date.now() + ALONE_MS;
  return one;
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
  const mine = ownTurn(rankOf(pathname), request.signal);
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
    if (since !== epoch) return;
    running -= 1;
    next();
  };
  try {
    if ((navigator.locks as LockManager | undefined) !== undefined) letGo = await sharedTurn(request.signal);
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
