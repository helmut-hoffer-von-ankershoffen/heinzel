// What a Heinzel asks stands below the newest message: when a new card comes, the chat shows it down to its buttons.
import { type RefObject, useEffect, useRef } from "react";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { type CardInView, cardInView } from "@/lib/cardInView";

/** The place the cards stand in; `newest` changes when the conversation has moved to a new message. */
export function useCardInView(
  sessionId: string,
  list: RefObject<HTMLElement | null>,
  end: RefObject<HTMLElement | null>,
  newest: string,
): RefObject<HTMLDivElement | null> {
  const cards = useRef<HTMLDivElement>(null);
  const view = useRef<CardInView | null>(null);
  const known = useRef<ReadonlySet<string>>(new Set());
  useEffect(() => {
    if (!list.current || !end.current || !cards.current || typeof ResizeObserver === "undefined") return;
    view.current = cardInView(list.current, end.current, cards.current);
    return () => view.current?.stop();
  }, [list, end]);
  const asks = useHeinzelJobs(sessionId).data?.asks ?? [];
  const open = asks.flatMap((ask) => (ask.state === "open" ? [ask.digest] : [])).join(" ");
  useEffect(() => {
    const now = open.split(" ").filter(Boolean);
    const fresh = now.some((digest) => !known.current.has(digest));
    known.current = new Set(now);
    if (fresh) view.current?.arrived();
  }, [open]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new message is the occasion, not an input
  useEffect(() => view.current?.offer(), [newest]);
  return cards;
}
