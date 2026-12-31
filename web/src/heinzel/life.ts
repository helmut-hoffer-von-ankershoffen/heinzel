// A Heinzel's birthday and its life so far (`hz heinzel life`): hz writes a line for each day, and at night it makes
// weeks and months of the older ones. The lines hold nothing private and no stranger's words.
import { useQuery } from "@tanstack/react-query";
import { useCallback } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useNewestParams, useSearchParams } from "@/lib/address";
import { clearChatLink, OPEN_CHAT } from "@/lib/chatIntent";

export type LifeEntry = {
  /** A day, or the first and the last one of a week or a month. */
  first: string;
  last?: string | null;
  text: string;
  kind: "born" | "turn" | "day" | "week" | "month";
  source: string;
  /** Its place in the chat; none when there is no message to open. */
  cursor?: string | null;
};
export type Life = {
  made_at: string | null;
  /** In whose chat it was made; its name may be empty. */
  made_by: { session_id: string; name: string } | null;
  /** The oldest first. */
  entries: LifeEntry[];
};

export const useLife = (sessionId: string) =>
  useQuery({
    queryKey: keys.heinzel.life(sessionId),
    queryFn: () => unwrap(api.GET("/heinzel/life", { params: { query: { session_id: sessionId } } })),
    retry: false,
  });

/** The computer it lives on. Empty or null: hz doesn't know. The town at most, never an address. */
export type Home = { computer: string; kind: string; town: string | null; since: string | null };

export const useHome = (sessionId: string) =>
  useQuery({
    queryKey: keys.heinzel.home(sessionId),
    queryFn: () => unwrap(api.GET("/heinzel/home", { params: { query: { session_id: sessionId } } })),
    retry: false,
  });

/** Open the chat at one message, as a hit of its search does. */
export function useOpenChatAt(sessionId: string) {
  const [, setParams] = useSearchParams();
  const newest = useNewestParams();
  return useCallback(
    (cursor: string) => {
      const next = newest();
      clearChatLink(next);
      next.set("chat", sessionId);
      setParams(next, { flushSync: true, state: { conversationJump: { sessionId, cursor } } });
      window.dispatchEvent(new Event(OPEN_CHAT));
    },
    [newest, sessionId, setParams],
  );
}

const PARTS = { day: "numeric", month: "long", timeZone: "UTC" } as const;
const noon = (day: string) => new Date(`${day}T12:00:00Z`);

/** "3 November", "3–9 November", "November": with the year when it is not this one. */
export function spanWords({ first, last, kind }: Pick<LifeEntry, "first" | "last" | "kind">, today: string): string {
  const year = first.slice(0, 4) === today.slice(0, 4) ? undefined : ("numeric" as const);
  if (kind === "month")
    return new Intl.DateTimeFormat("en-GB", { month: "long", year, timeZone: "UTC" }).format(noon(first));
  const format = new Intl.DateTimeFormat("en-GB", { ...PARTS, year });
  return last && last !== first ? format.formatRange(noon(first), noon(last)) : format.format(noon(first));
}
