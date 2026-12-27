// The words of an answer while it is written. They live beside the page's own state: every word draws the one bubble
// that grows, and not the chat around it, however long that is.
import { type ReactNode, useLayoutEffect, useSyncExternalStore } from "react";

export type Growing = {
  /** What is written so far; null before the first word and once the answer is whole. */
  text: () => string | null;
  set: (next: string | null) => void;
  subscribe: (draw: () => void) => () => void;
};

export function growingAnswer(): Growing {
  let now: string | null = null;
  const draws = new Set<() => void>();
  return {
    text: () => now,
    set: (next) => {
      if (next === now) return;
      now = next;
      for (const draw of draws) draw();
    },
    subscribe: (draw) => {
      draws.add(draw);
      return () => void draws.delete(draw);
    },
  };
}

/** What `of` makes of the words so far; the caller is drawn anew only when that changes, so it answers in steps. */
export function useGrowing<Of extends string | number | null>(growing: Growing, of: (text: string) => Of): Of {
  return useSyncExternalStore(growing.subscribe, () => of(growing.text() ?? ""));
}

/** Draws `children` anew with each word; `onGrown` is called before the frame that shows it. */
export function GrowingAnswer({
  growing,
  onGrown,
  children,
}: {
  growing: Growing;
  onGrown: () => void;
  children: (text: string | null) => ReactNode;
}): ReactNode {
  const text = useSyncExternalStore(growing.subscribe, growing.text);
  // biome-ignore lint/correctness/useExhaustiveDependencies: once per word, whatever else is drawn
  useLayoutEffect(() => {
    if (text) onGrown();
  }, [text]);
  return children(text);
}
