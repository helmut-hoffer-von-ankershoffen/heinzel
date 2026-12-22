import { spawn } from "node:child_process";
import { expect, it, vi } from "vitest";
import { lateness, spent, startBudget, startMeter } from "./budget";

// How long this machine takes for anything is not asserted here: a starved one (a demoted run beside busy virtual
// machines) made that fail. The clock is made up, or a real one is only compared with itself.
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** What counts, in seconds, of a wait whose heartbeats came `gap` milliseconds apart. */
function counted(wall: number, gap: number, cpuTime = 0.1): number {
  const beat = lateness(0);
  let late = 0;
  for (let now = gap; now <= wall * 1000; now += gap) late = beat(now);
  return spent(wall, cpuTime, late / 1000);
}

it("counts a wait and CPU time in full, and leaves out a stall", () => {
  expect(spent(21, 0.1, 0)).toBe(21);
  expect(spent(21, 21, 21)).toBe(21);
  expect(spent(30, 15, 15)).toBe(30);
  expect(spent(30, 1, 28)).toBe(3);
});

it("counts a wait in full while the process gets the CPU when it asks", () => {
  expect(counted(21, 10)).toBe(21);
  expect(counted(21, 12)).toBe(21); // a timer's jitter
});

it("leaves out the time of a process that waits for the CPU at every turn, however short each wait is", () => {
  // The run that stopped a release: 4.6 s for 0.1 s of work, never stalled for as much as 100 ms.
  expect(counted(4.6, 90)).toBeLessThan(1);
  expect(counted(4.6, 40)).toBeLessThan(1.5);
  expect(counted(60, 60, 25)).toBeGreaterThan(20); // 25 s of CPU time stay too slow, starved or not
});

it("counts a real wait, and fails a test for it", async () => {
  const meter = startMeter();
  const over = startBudget(0.2);
  while (meter.read().seconds < 0.3) await sleep(10);
  meter.end();
  expect(over).toThrow("Too slow: ");
});

it("fails a test by the CPU time it used", () => {
  const over = startBudget(0.3);
  const used = process.cpuUsage();
  while (process.cpuUsage(used).user < 600_000);
  expect(over).toThrow("Too slow: ");
});

it("leaves out the time a process was stopped", async () => {
  const meter = startMeter();
  const waker = spawn("sh", ["-c", `kill -STOP ${process.pid}; sleep 2; kill -CONT ${process.pid}`]);
  await new Promise((resolve) => waker.once("exit", resolve));
  const { wall, seconds } = meter.end();
  expect(wall - seconds).toBeGreaterThan(1.9);
});

it("measures real time under fake timers", () => {
  vi.useFakeTimers();
  const meter = startMeter();
  vi.advanceTimersByTime(30_000);
  vi.useRealTimers();
  expect(meter.end().wall).toBeLessThan(30);
});
