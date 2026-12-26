import { type RefCallback, useCallback, useRef } from "react";
import { pullCard } from "./pullAway";

/** The `ref` of a card that comes along with the pointer: `away` is what its X does; without one it springs back. */
export function useFollows(away?: () => unknown): RefCallback<HTMLElement> {
  const latest = useRef(away);
  latest.current = away;
  const goes = away !== undefined;
  return useCallback((card) => (card ? pullCard(card, goes ? () => latest.current?.() : null) : undefined), [goes]);
}
