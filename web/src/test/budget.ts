// A test has 20 s, and a stalled machine turns no test red. A stall shows in a heartbeat that comes late: that time is
// not the test's, unless the test itself used the CPU meanwhile. A test that sleeps keeps the heartbeat on time, so its
// wait counts in full. vitest runs each file in a process of its own, so the process's CPU time is the test's.
export const BUDGET_SECONDS = 20;
/** Short, because each beat proves only its own length: a starved process waits for the CPU again at every turn of its
 * event loop, and a beat of 50 ms that came 50 ms late still counted 100 ms of that as the test's. */
const BEAT_MS = 10;
/** A beat this much late is only a timer's usual jitter. */
const JITTER_MS = 3;

// Bound before a test installs fake timers.
const clock = performance.now.bind(performance);
const cpu = process.cpuUsage.bind(process);
const every = globalThis.setInterval;
const stop = globalThis.clearInterval;

/** The seconds that count for a test: never more than its wall time, and all of it when nothing stalled. */
export function spent(wall: number, cpuTime: number, late: number): number {
  return Math.min(wall, cpuTime + Math.max(0, wall - late));
}

/** Adds up how late each beat came: feed it the time of every beat, in milliseconds. */
export function lateness(start: number): (now: number) => number {
  let last = start;
  let late = 0;
  return (now) => {
    const waited = now - last - BEAT_MS;
    if (waited > JITTER_MS) late += waited;
    last = now;
    return late;
  };
}

type Measured = { wall: number; cpuTime: number; seconds: number };

/** Measures from now on: `read` says what counted so far, in seconds, and `end` ends it. */
export function startMeter(): { read: () => Measured; end: () => Measured } {
  const start = clock();
  const used = cpu();
  const beat = lateness(start);
  const heart = every(() => beat(clock()), BEAT_MS);
  const read = () => {
    const now = clock();
    const { user, system } = cpu(used);
    const [wall, cpuTime] = [(now - start) / 1e3, (user + system) / 1e6];
    return { wall, cpuTime, seconds: spent(wall, cpuTime, beat(now) / 1e3) };
  };
  return {
    read,
    end: () => {
      stop(heart);
      return read();
    },
  };
}

/** Starts measuring; the result ends it, and throws when the test took longer than `limit` seconds. */
export function startBudget(limit = BUDGET_SECONDS): () => void {
  const meter = startMeter();
  return () => {
    const { wall, cpuTime, seconds } = meter.end();
    if (seconds > limit) {
      const parts = `${wall.toFixed(1)} s of wall time, ${cpuTime.toFixed(1)} s of CPU time`;
      throw new Error(`Too slow: ${seconds.toFixed(1)} s without stalls, over the limit of ${limit} s (${parts})`);
    }
  };
}
