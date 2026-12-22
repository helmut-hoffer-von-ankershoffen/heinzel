import { spawn } from "node:child_process";
import { expect, it, vi } from "vitest";
import { spent, startBudget } from "./budget";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

it("counts a wait and CPU time in full, and leaves out a stall", () => {
  expect(spent(21, 0.1, 0)).toBe(21);
  expect(spent(21, 21, 21)).toBe(21);
  expect(spent(30, 15, 15)).toBe(30);
  expect(spent(30, 1, 28)).toBe(3);
});

it("fails a test that only waits", async () => {
  const over = startBudget(0.3);
  await sleep(600);
  expect(over).toThrow("Too slow: ");
});

it("fails a test by the CPU time it used", () => {
  const over = startBudget(0.3);
  const used = process.cpuUsage();
  while (process.cpuUsage(used).user < 600_000);
  expect(over).toThrow("Too slow: ");
});

it("passes a test whose process was stopped meanwhile", async () => {
  const over = startBudget(1.5);
  const start = performance.now();
  const waker = spawn("sh", ["-c", `kill -STOP ${process.pid}; sleep 2; kill -CONT ${process.pid}`]);
  await new Promise((resolve) => waker.once("exit", resolve));
  expect(performance.now() - start).toBeGreaterThan(1_900);
  expect(over).not.toThrow();
});

it("measures real time under fake timers", () => {
  vi.useFakeTimers();
  const over = startBudget(1);
  vi.advanceTimersByTime(30_000);
  vi.useRealTimers();
  expect(over).not.toThrow();
});
