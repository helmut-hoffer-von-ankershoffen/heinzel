// Looking for words in a chat (ADR 0234): what is asked, what hz found, and which of the places somebody stands at.
import { useQuery } from "@tanstack/react-query";
import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/api/client";
import { keys } from "@/api/keys";
import { result } from "@/chat/sessionQuery";

export type Asked = {
  words: string;
  who: "person" | "heinzel" | null;
  files: boolean;
  /** Days, as `2026-12-16`; empty: all. */
  since: string;
  until: string;
  /** Every Heinzel's chat, not this one alone. */
  all: boolean;
};
export const NOTHING: Asked = { words: "", who: null, files: false, since: "", until: "", all: false };

/** So long after the last letter hz is asked. */
const TYPED_MS = 60;
const NONE: readonly number[] = [];

/** Whether there is anything to look for; a word alone is enough, and so is a day or "with files". */
export const asks = ({ words, files, since, until }: Asked) => Boolean(words.trim() || files || since || until);

export type Find = ReturnType<typeof useFind>;

export function useFind(sessionId: string, zone: string, newest: string, open: boolean) {
  const [asked, setAsked] = useState(NOTHING);
  const [settled, setSettled] = useState(NOTHING);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(asked), TYPED_MS);
    return () => window.clearTimeout(timer);
  }, [asked]);
  const wanted = open && asks(settled);
  const read = useQuery({
    queryKey: keys.heinzel.chatFind(settled.all ? null : sessionId, zone, newest, settled),
    queryFn: ({ signal }) =>
      result(
        api.POST("/heinzel/chat-find", {
          body: {
            question: {
              session_id: settled.all ? null : sessionId,
              words: settled.words.trim(),
              who: settled.who,
              files: settled.files,
              since: settled.since || null,
              until: settled.until || null,
              zone,
            },
          },
          signal,
        }),
      ),
    enabled: wanted,
    placeholderData: (previous) => previous,
    retry: false,
    gcTime: 60_000,
  });
  const found = wanted ? read.data : undefined;
  const places = (!settled.all && found?.places) || NONE;
  const marked = useMemo(() => new Map(places.map((one, index) => [one, index])), [places]);
  /** The place somebody stands at; kept by its number, for a new message moves all of them on by one. */
  const [stands, setStands] = useState<number | null>(null);
  /** Which one that is, the newest first; -1 before they went to one. */
  const at = stands === null ? -1 : (marked.get(stands) ?? -1);
  const place = at >= 0 ? places[at] : undefined;
  // Other words are another walk; a new message in the chat is none.
  const walked = useRef(settled);
  if (walked.current !== settled) {
    walked.current = settled;
    if (stands !== null) setStands(null);
  }
  const step = useCallback(
    (by: 1 | -1) =>
      setStands((now) => {
        const from = now === null ? -1 : (marked.get(now) ?? -1);
        return places[(Math.max(from, by > 0 ? -1 : 0) + by + places.length) % places.length] ?? null;
      }),
    [marked, places],
  );
  /** The next search begins empty, for one that is opened again leads nowhere by itself. */
  const clear = useCallback(() => {
    setAsked(NOTHING);
    setSettled(NOTHING);
  }, []);
  return {
    ...{ asked, clear, setAsked, found, places: useDeferredValue(places), at, setStands, place, step },
    busy: asks(asked) && (asked !== settled || read.isFetching),
    /** What is shown belongs to the words before. */
    stale: asked !== settled || read.isPlaceholderData,
    failed: wanted && read.isError,
    again: read.refetch,
    marked,
  };
}
