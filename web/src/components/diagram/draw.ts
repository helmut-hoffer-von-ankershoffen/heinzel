// Asks for the drawing of a diagram, one after the other, and keeps the last ones: an answer that is drawn anew at its
// end, or a chat that is opened again, shows them at once.
import type { Ask, Drawn, Undrawn } from "./render";

/** To fetch Mermaid over a slow line, and then to draw. */
export const LOAD_MS = 30_000;
export const DRAW_MS = 4_000;
/** Nobody asked for so long: the worker and what it holds goes. */
const IDLE_MS = 60_000;
const KEPT = 40;

const kept = new Map<string, Drawn | Undrawn>();
export const keyOf = ({ text, look, width }: Ask): string => JSON.stringify([text, width, look]);
export const isDrawn = (one: Drawn | Undrawn): one is Drawn => "svg" in one;

/** What is known already. */
export function known(key: string): Drawn | Undrawn | null {
  const found = kept.get(key);
  if (!found) return null;
  kept.delete(key);
  kept.set(key, found);
  return found;
}

function keep(key: string, done: Drawn | Undrawn) {
  kept.set(key, done);
  for (const oldest of kept.keys()) {
    if (kept.size <= KEPT) break;
    kept.delete(oldest);
  }
}

let worker: Worker | null = null;
let idle = 0;
let asked = 0;
function end() {
  worker?.terminate();
  worker = null;
}

function once(ask: Ask): Promise<Drawn | Undrawn> {
  window.clearTimeout(idle);
  return new Promise((resolve) => {
    asked += 1;
    const id = asked;
    let clock = 0;
    const done = (what: Drawn | Undrawn, broken = false) => {
      window.clearTimeout(clock);
      if (broken) end();
      idle = window.setTimeout(end, IDLE_MS);
      resolve(what);
    };
    try {
      worker ??= new Worker(new URL("./draw.worker.ts", import.meta.url), { type: "module" });
      worker.onmessage = ({ data }: MessageEvent<{ id: number; began?: boolean; done?: Drawn | Undrawn }>) => {
        if (data.id !== id) return;
        if (data.done) return done(data.done);
        window.clearTimeout(clock);
        clock = window.setTimeout(() => done({ why: "slow" }, true), DRAW_MS);
      };
      worker.onerror = () => done({ why: "none" }, true);
      clock = window.setTimeout(() => done({ why: "none" }, true), LOAD_MS);
      worker.postMessage({ id, ...ask });
    } catch {
      done({ why: "none" }, true);
    }
  });
}

const waiting = new Map<string, Promise<Drawn | Undrawn>>();
let last: Promise<unknown> = Promise.resolve();

export function draw(ask: Ask): Promise<Drawn | Undrawn> {
  const key = keyOf(ask);
  const found = known(key);
  if (found) return Promise.resolve(found);
  const already = waiting.get(key);
  if (already) return already;
  const next = last.then(() => once(ask));
  last = next;
  waiting.set(key, next);
  void next.then((done) => {
    waiting.delete(key);
    // What could not be fetched may come the next time.
    if (isDrawn(done) || done.why !== "none") keep(key, done);
  });
  return next;
}
