// A test has 20 s, and a stalled machine turns no test red. A stall shows in a heartbeat that comes late: that time is
// not the test's, unless the test itself used the CPU meanwhile. A test that sleeps keeps the heartbeat on time, so its
// wait counts in full. vitest runs each file in a process of its own, so the process's CPU time is the test's.
export const BUDGET_SECONDS = 20;
const BEAT_MS = 50;

// Bound before a test installs fake timers.
const clock = performance.now.bind(performance);
const cpu = process.cpuUsage.bind(process);
const every = globalThis.setInterval;
const stop = globalThis.clearInterval;

/** The seconds that count for a test: never more than its wall time, and all of it when nothing stalled. */
export function spent(wall: number, cpuTime: number, late: number): number {
  return Math.min(wall, cpuTime + Math.max(0, wall - late));
}

/** Starts measuring; the result ends it, and throws when the test took longer than `limit` seconds. */
export function startBudget(limit = BUDGET_SECONDS): () => void {
  const start = clock();
  const used = cpu();
  let last = start;
  let late = 0;
  const beat = () => {
    const now = clock();
    if (now - last > 2 * BEAT_MS) late += now - last - BEAT_MS; // less is a timer's usual jitter
    last = now;
  };
  const heart = every(beat, BEAT_MS);
  return () => {
    stop(heart);
    beat();
    const { user, system } = cpu(used);
    const wall = (clock() - start) / 1e3;
    const cpuTime = (user + system) / 1e6;
    const seconds = spent(wall, cpuTime, late / 1e3);
    if (seconds > limit) {
      const parts = `${wall.toFixed(1)} s of wall time, ${cpuTime.toFixed(1)} s of CPU time`;
      throw new Error(`Too slow: ${seconds.toFixed(1)} s without stalls, over the limit of ${limit} s (${parts})`);
    }
  };
}
