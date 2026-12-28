// The number a random widget shows now: one for all places it stands in, and another one at each press.
import { useEffect, useSyncExternalStore } from "react";

type Drawn = { low: number; high: number; value: number };
const numbers = new Map<string, Drawn>();
const listeners = new Set<() => void>();

/** A whole number from `low` to `high`, each as likely as the others. */
export function draw(low: number, high: number): number {
  const room = high - low + 1;
  const fair = 2 ** 32 - (2 ** 32 % room);
  const cast = new Uint32Array(1);
  do crypto.getRandomValues(cast);
  while ((cast[0] ?? 0) >= fair);
  return low + ((cast[0] ?? 0) % room);
}

function current(id: string, low: number, high: number): number {
  const known = numbers.get(id);
  if (known?.low === low && known.high === high) return known.value;
  const value = draw(low, high);
  numbers.set(id, { low, high, value });
  return value;
}

const again = (id: string, low: number, high: number) => {
  numbers.set(id, { low, high, value: draw(low, high) });
  for (const changed of listeners) changed();
};

/** One clock for each widget that makes its number anew by itself, however many places show it. */
const clocks = new Map<string, { every: number; shown: number; timer: number }>();

function startClock(id: string, low: number, high: number, every: number): () => void {
  const key = `${id} ${low} ${high} ${every}`;
  const clock = clocks.get(key) ?? {
    every,
    shown: 0,
    timer: window.setInterval(() => document.hidden || again(id, low, high), every * 1000),
  };
  clock.shown += 1;
  clocks.set(key, clock);
  return () => {
    clock.shown -= 1;
    if (clock.shown) return;
    window.clearInterval(clock.timer);
    clocks.delete(key);
  };
}

export function useDrawn(
  id: string,
  low: number,
  high: number,
  every?: number | null,
): [value: number, again: () => void] {
  useEffect(() => (every ? startClock(id, low, high, every) : undefined), [id, low, high, every]);
  const value = useSyncExternalStore(
    (changed) => {
      listeners.add(changed);
      return () => listeners.delete(changed);
    },
    () => current(id, low, high),
  );
  return [value, () => again(id, low, high)];
}
