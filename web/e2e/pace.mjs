// How much slower than a person's Mac the machine of CI is right now, for the walks that hold hz to half a second. Its
// four processors are slow, and other browser walks share them: without this such a walk measures the machine.
// The same small piece of work is timed again and again while hz is at rest, in the very run whose times are judged. It
// has nothing to do with hz: when hz itself gets slower, the pace stays as it is and the walk fails.
// On any machine that is not CI's the pace is 1: there the promise holds as it is written.

/** What the piece of work takes on a person's Mac (M5 Pro, Node 24), in milliseconds. */
const ON_A_MAC_MS = 3;
/** So much slower a machine may be; beyond that the walk fails all the same. */
const MOST = 3;

/** Work like that of a page and of hz: text is written, read again and put in order. */
function piece() {
  const rows = Array.from({ length: 2_000 }, (_, at) => ({
    id: `row-${(at * 7919) % 2_000}`,
    at,
    words: ["a", "b", at],
  }));
  let kept = rows;
  for (let round = 0; round < 3; round += 1)
    kept = JSON.parse(JSON.stringify(kept)).sort((a, b) => a.id.localeCompare(b.id));
  return kept.length;
}

const timed = () => {
  const began = performance.now();
  piece();
  return performance.now() - began;
};
const middle = (some) => some.toSorted((a, b) => a - b)[Math.floor(some.length / 2)];
const times = [];

/** Rest for `ms`, and time the piece of work meanwhile. Call it where the walk waits until hz has nothing to do. */
export async function restAndTime(ms) {
  if (!times.length) for (let warm = 0; warm < 20; warm += 1) piece();
  const until = performance.now() + ms;
  // The first half is for what the last change left to do.
  await new Promise((done) => setTimeout(done, ms / 2));
  while (performance.now() < until - 60) {
    times.push(timed());
    await new Promise((done) => setTimeout(done, 40));
  }
  await new Promise((done) => setTimeout(done, Math.max(0, until - performance.now())));
}

/** By how much the limits of this run are longer: 1 on a person's Mac, and never more than `MOST`. */
export function pace(env = process.env) {
  if (!env.CI || !times.length) return 1;
  return Math.min(MOST, Math.max(1, middle(times) / ON_A_MAC_MS));
}

/** What was measured, for the line a walk prints. */
export const measured = () => ({ piece_ms: Number(middle(times).toFixed(2)), pace: Number(pace().toFixed(2)) });
