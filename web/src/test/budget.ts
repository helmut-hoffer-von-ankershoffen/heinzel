// A slow test is judged by the CPU time it used, so a stalled machine turns no test red (the Python side's rule,
// src/heinzel/testing/_limits.py). vitest runs each file in a process of its own, so the process's CPU time is the test's.
export const BUDGET_SECONDS = 20;

const clock = performance.now.bind(performance); // bound before a test installs fake timers
const cpu = process.cpuUsage.bind(process);

/** Throws for a test over the budget by CPU time; says so when only its wall time was (a wait, or a stall). */
export function judge(name: string, cpuSeconds: number, wallSeconds: number): void {
  if (cpuSeconds > BUDGET_SECONDS) {
    throw new Error(`Too slow: ${cpuSeconds.toFixed(1)} s of CPU time, over the limit of ${BUDGET_SECONDS} s`);
  }
  if (wallSeconds > BUDGET_SECONDS) {
    console.warn(`${name}: ${wallSeconds.toFixed(1)} s of wall time with ${cpuSeconds.toFixed(1)} s of CPU time`);
  }
}

/** Starts measuring; call the result when the test is over. */
export function startBudget(): (name: string) => void {
  const wall = clock();
  const used = cpu();
  return (name) => {
    const { user, system } = cpu(used);
    judge(name, (user + system) / 1e6, (clock() - wall) / 1e3);
  };
}
