// What a Heinzel asks stands below the newest message: when a new card comes, the chat shows it down to its buttons,
// unless another one is before the person already: then it says how many wait below.
import { useQuery } from "@tanstack/react-query";
import { type RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useDataRights, useWebSearches } from "@/api/queries";
import { readActions, waits } from "@/chat/HeinzelActions";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { type Below, type CardInView, cardInView } from "@/lib/cardInView";
import type { AtEnd } from "@/lib/stayAtEnd";

/**
 * The place the cards stand in; `newest` changes when the conversation has moved to a new message. A question about data
 * or a search goes while the Heinzel answers and is a new one afterwards, so it is brought into view again.
 */
export function useCardInView(
  sessionId: string,
  list: RefObject<HTMLElement | null>,
  end: RefObject<HTMLElement | null>,
  newest: string,
  listEnd?: RefObject<Pick<AtEnd, "follows" | "reads"> | null>,
): { cards: RefObject<HTMLDivElement | null>; below: Below; open: string[] } {
  const cards = useRef<HTMLDivElement>(null);
  const view = useRef<CardInView | null>(null);
  const [below, setBelow] = useState<Below>({ count: 0, more: false });
  const known = useRef<ReadonlySet<string>>(new Set());
  useLayoutEffect(() => {
    if (!list.current || !end.current || !cards.current || typeof ResizeObserver === "undefined") return;
    const follows = () => listEnd?.current?.follows() ?? false;
    const reads = () => listEnd?.current?.reads() ?? false;
    view.current = cardInView(list.current, end.current, cards.current, follows, setBelow, reads);
    return () => view.current?.stop();
  }, [list, end, listEnd]);
  const asks = useHeinzelJobs(sessionId).data?.asks ?? [];
  const questions = useDataRights(sessionId, newest).data?.questions ?? [];
  const search = useWebSearches(sessionId, newest).data?.question;
  const chats = useQuery(readActions(sessionId, newest)).data ?? [];
  const open = [
    ...asks.flatMap((ask) => (ask.state === "open" ? [ask.digest] : [])),
    ...questions.map(({ id }) => `data-${id}`),
    ...(search ? [`search-${search.id}`] : []),
    ...chats.flatMap(({ id, actions }) => (actions ?? []).filter(waits).map((action) => `action-${id}-${action.id}`)),
  ].join(" ");
  // Before it is painted: a card that stands below the edge first, and jumps up later, meets a finger on its way.
  useLayoutEffect(() => {
    const now = open.split(" ").filter(Boolean);
    const fresh = now.some((digest) => !known.current.has(digest));
    known.current = new Set(now);
    if (fresh) view.current?.arrived();
  }, [open]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new message is the occasion, not an input
  useEffect(() => view.current?.offer(), [newest]);
  return { cards, below, open: open.split(" ").filter(Boolean) };
}
