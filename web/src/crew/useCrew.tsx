// The messages between Heinzels, woven into the chat of one of them.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useHeinzelSessions } from "@/api/queries";
import { useThere } from "@/api/there";
import type { DurableChat } from "@/chat/DurableSession";
import { useGrowing } from "@/chat/growingAnswer";
import { DayHeading } from "@/chat/MessageTime";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import { CrewTalk, type Known } from "./CrewTalk";
import { isWoken, placed, withoutQuotes } from "./place";
import type { CrewMessage } from "./types";

const DAY = 86_400_000;
/** How far back a chat asks; hz tells of sixty days at most, and an older report has the words in its own text. */
const REACH = [2, 7, 30, 60];
const WORKING_MS = 2_000;
const RESTING_MS = 20_000;

function reachOf(first: string | null | undefined): number {
  const days = first ? Math.ceil((Date.now() - Date.parse(first)) / DAY) + 1 : 0;
  return REACH.find((each) => each >= days) ?? 60;
}

/** Whether somebody may be reading or answering right now. What waits for longer is asked for in the calm rhythm. */
const SOON = 15 * 60_000;
const onItsWay = (messages: CrewMessage[] | undefined) =>
  messages?.some(
    ({ at, reached }) =>
      Date.now() - Date.parse(at) < SOON &&
      reached?.some(({ state, over }) => state === "arrived" || (state === "read" && !over)),
  );

type Chat = Pick<
  DurableChat,
  | "dayStartAt"
  | "foreignHead"
  | "growing"
  | "headWaits"
  | "listEnd"
  | "newestKey"
  | "pages"
  | "query"
  | "sessionId"
  | "working"
  | "zone"
>;

export function useCrew(chat: Chat) {
  const { dayStartAt, foreignHead, growing, headWaits, listEnd, newestKey, pages, query, sessionId, working, zone } =
    chat;
  const client = useQueryClient();
  // One yes with the first word, not one for each: a growing answer draws only its own bubble.
  const writes = useGrowing(growing, (text) => (text ? 1 : null)) !== null;
  const works = working !== null || writes;
  const days = reachOf(pages.messages.find(({ at }) => at)?.at);
  const there = useThere(sessionId);
  const read = useQuery({
    queryKey: keys.heinzel.crewMessages(sessionId, days, newestKey),
    queryFn: () => unwrap(api.GET("/heinzel/messages", { params: { query: { session_id: sessionId, days } } })),
    enabled: !there && query.data !== undefined,
    placeholderData: (previous) => previous,
    retry: false,
    // An hz that has no messages yet answers with an error: then it is not asked again until something new is said.
    refetchInterval: ({ state }) =>
      state.error ? false : works || onItsWay(state.data?.messages) ? WORKING_MS : RESTING_MS,
    meta: HEARTBEAT,
  });
  // What was said between Heinzels in a part that its person went back from goes with it.
  const gone = query.data?.rewound?.away;
  const messages = (read.data?.messages ?? []).filter(
    ({ at }) =>
      !gone?.some(({ since, until }) => Date.parse(at) >= Date.parse(since) && Date.parse(at) <= Date.parse(until)),
  );
  // Another Heinzel's message gives this one a turn that nobody here has begun: its report is read when it is there.
  const now = read.data && JSON.stringify(messages.map(({ message_id, reached }) => [message_id, reached]));
  const before = useRef(now);
  useEffect(() => {
    if (now === undefined || now === before.current) return;
    if (before.current !== undefined && !works)
      void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
    before.current = now;
  }, [client, sessionId, now, works]);
  // They come a moment after the conversation, and while an answer is written: who is at its end stays there.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `now` is what makes the list longer
  useLayoutEffect(() => {
    listEnd.current?.grown();
  }, [now, listEnd]);

  const known: Known = new Map((useHeinzelSessions(true).data?.sessions ?? []).map((one) => [one.session_id, one]));
  const rows = pages.messages;
  const at = placed(messages, rows, sessionId, {
    older: pages.hasOlder,
    newer: !pages.atEnd,
    // One that failed says why, and one that waits for the person says what can be done.
    stays: (index) => {
      const row = rows[index];
      const outcome = row?.job_run?.outcome;
      const answered = rows[index + 1]?.role === "assistant";
      return (
        outcome === "skipped" ||
        (outcome === "failed" && !answered) ||
        (row?.id === foreignHead?.id && headWaits === "failed")
      );
    },
  });
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set());
  const talk = (some: CrewMessage[] | undefined, folded = false): ReactNode => {
    const id = some?.[0]?.message_id;
    if (!some || !id) return null;
    const onOpen = (open: boolean) =>
      setOpened((all) => new Set(open ? [...all, id] : [...all].filter((each) => each !== id)));
    return (
      <CrewTalk
        key={`crew-${id}`}
        messages={some}
        folded={folded}
        open={opened.has(id)}
        onOpen={onOpen}
        sessionId={sessionId}
        known={known}
        zone={zone}
      />
    );
  };
  return {
    /** The rows of the conversation as `draw` draws them, with the messages in their places between them. */
    rows: (draw: (message: (typeof rows)[number], index: number) => ReactNode): ReactNode[] =>
      rows.flatMap((message, index): ReactNode[] => {
        if (at.covered.has(index))
          return message.at && dayStartAt.has(index)
            ? [<DayHeading key={`crew-day-${message.seq}`} at={message.at} zone={zone} />]
            : [];
        const some = talk(at.before.get(index));
        return some ? [some, draw(message, index)] : [draw(message, index)];
      }),
    /** What a row says, without what stands above it as lines of their own. */
    words: (message: (typeof rows)[number], index: number): string =>
      message.role === "assistant" && isWoken(message)
        ? withoutQuotes(message.text, at.before.get(index)?.length ?? 0)
        : message.text,
    /** Below the last row: what was written while this answer is on its way. */
    end: talk(at.end, works),
    /** Below the answer that is being written: what came meanwhile and is read next. */
    waiting: talk(at.waiting, works),
  };
}
