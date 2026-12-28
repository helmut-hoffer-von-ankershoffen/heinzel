// The conversation as it is read: hz gives the newest messages, and the pages before them when the person asks. What was
// once on the screen stays there while the conversation goes on, so a new answer never pushes an older one off its top.
import { type RefObject, useCallback, useLayoutEffect, useRef, useState } from "react";
import { api, problem, type SchemaSessionSnapshot } from "@/api/client";

type Messages = NonNullable<SchemaSessionSnapshot["messages"]>;
type Page = Pick<SchemaSessionSnapshot, "messages" | "set_aside" | "earlier_cursor" | "next_cursor">;

/** Messages in a row, with nothing missing between them. */
export type Stretch = {
  messages: Messages;
  /** Those of them that were left without an answer. */
  left: string[];
  /** Leads to the page before them; null at the first message. */
  earlier: string | null;
  /** Leads to the page behind them; null at the newest message. */
  later: string | null;
};

const stretch = (page: Page): Stretch => ({
  messages: page.messages ?? [],
  left: page.set_aside ?? [],
  earlier: page.earlier_cursor ?? null,
  later: page.next_cursor ?? null,
});

/** `before` with `after` behind it; where both have a message, `after` was read later and counts. */
function followed(before: Stretch, after: Stretch): Stretch {
  const seam = after.messages[0]?.seq;
  if (seam === undefined) return { ...before, later: after.later };
  const messages = before.messages.filter((message) => message.seq < seam);
  if (!messages.length) return after;
  const known = new Set(messages.map((message) => message.id));
  return {
    messages: [...messages, ...after.messages],
    left: [...before.left.filter((id) => known.has(id)), ...after.left],
    earlier: before.earlier,
    later: after.later,
  };
}

/** What is shown once hz told its newest messages again; it starts over when some between the two were never read. */
export function renewed(shown: Stretch | null, newest: Page): Stretch {
  const now = stretch(newest);
  const last = shown?.messages.at(-1)?.seq;
  const first = now.messages[0]?.seq;
  return shown && last !== undefined && first !== undefined && last >= first ? followed(shown, now) : now;
}

/** What of the talk its person went back from, as one word to compare: another one, and other messages count. */
const awayOf = (talk: Pick<SchemaSessionSnapshot, "rewound"> | undefined) => JSON.stringify(talk?.rewound?.away ?? []);

type Reading = { way: "earlier" | "later" | "jump"; cursor: string; failed: boolean };

const rowOf = (list: HTMLElement | null, seq: number | undefined) =>
  seq === undefined ? null : (list?.querySelector<HTMLElement>(`#message-${seq}`) ?? null);

/** The stretch of the conversation on the screen: its end, or the one around a message that was looked for. */
export function useConversationPages(
  sessionId: string,
  newest: SchemaSessionSnapshot | undefined,
  list: RefObject<HTMLElement | null>,
) {
  const [end, setEnd] = useState<{ from: SchemaSessionSnapshot; shown: Stretch } | null>(null);
  const [elsewhere, setElsewhere] = useState<{ shown: Stretch; target: number | undefined; jump: number } | null>(null);
  const [reading, setReading] = useState<Reading | null>(null);
  const asked = useRef(0);
  // Kept in step while it is drawn, so that no frame shows an answer missing.
  let atEnd = end;
  let away = elsewhere;
  if (newest && end?.from !== newest) {
    atEnd = { from: newest, shown: renewed(end?.shown ?? null, newest) };
    setEnd(atEnd);
    // Gone back, or that undone: around the message that was looked for stand others now, if it is there at all.
    if (elsewhere && end && awayOf(end.from) !== awayOf(newest)) {
      away = null;
      setElsewhere(null);
    }
  }
  const counts = useRef("");
  counts.current = awayOf(newest);
  const shown = away?.shown ?? atEnd?.shown ?? null;

  // Older messages come in above: the first one of before stays where the eye is.
  const held = useRef<{ seq: number; top: number; focus: boolean } | null>(null);
  const first = shown?.messages[0]?.seq;
  useLayoutEffect(() => {
    const kept = held.current;
    if (!kept || !list.current || first === kept.seq) return;
    held.current = null;
    const row = rowOf(list.current, kept.seq);
    if (!row) return;
    list.current.scrollTop += row.getBoundingClientRect().top - kept.top;
    // The button that was pressed is gone with the first page: the keyboard goes on from the message it stood above.
    if (kept.focus && !list.current.contains(document.activeElement))
      row.querySelector<HTMLElement>("[data-message-time-row]")?.focus({ preventScroll: true });
  }, [first, list]);

  const read = async (way: Reading["way"], cursor: string) => {
    const mine = ++asked.current;
    setReading({ way, cursor, failed: false });
    try {
      const { data, error, response } = await api.GET("/heinzel/session", {
        params: { query: { session_id: sessionId, cursor } },
      });
      if (!response.ok || !data) throw problem(response.status, error);
      if (data.session_id !== sessionId) throw new Error("Unexpected personal session");
      if (mine !== asked.current) return;
      if (awayOf(data) !== counts.current) return setReading(null); // read before the person went back, or after
      const page = stretch(data);
      if (way === "jump") setElsewhere({ shown: page, target: page.messages[0]?.seq, jump: mine });
      else if (way === "earlier") {
        const row = rowOf(list.current, first);
        if (row && first !== undefined)
          held.current = {
            seq: first,
            top: row.getBoundingClientRect().top,
            focus: list.current?.contains(document.activeElement) ?? false,
          };
        const before = (now: Stretch) => ({ ...followed(page, now), earlier: page.earlier });
        if (elsewhere) setElsewhere((now) => now && { ...now, shown: before(now.shown) });
        else setEnd((now) => now && { ...now, shown: before(now.shown) });
      } else if (elsewhere) {
        const longer = followed(elsewhere.shown, page);
        if (longer.later === null && atEnd) {
          // Read down to the newest message: this is the conversation's end again.
          setEnd({ ...atEnd, shown: renewed(longer, atEnd.from) });
          setElsewhere(null);
        } else setElsewhere({ ...elsewhere, shown: longer });
      }
      setReading(null);
    } catch {
      if (mine === asked.current) setReading({ way, cursor, failed: true });
    }
  };
  const busy = reading !== null && !reading.failed;
  const jump = useRef(read);
  jump.current = read;
  return {
    messages: shown?.messages ?? [],
    left: shown?.left ?? [],
    /** Whether the newest message is the last one shown. */
    atEnd: away === null,
    /** The message that was looked for. */
    target: away?.target,
    /** Another number for each time one was looked for, also for the same message again. */
    jumped: away?.jump,
    busy,
    way: reading?.way,
    older: shown?.earlier && !busy ? () => void read("earlier", shown.earlier as string) : undefined,
    hasOlder: Boolean(shown?.earlier),
    newer: elsewhere?.shown.later && !busy ? () => void read("later", elsewhere.shown.later as string) : undefined,
    hasNewer: Boolean(elsewhere?.shown.later),
    again: reading?.failed ? () => void read(reading.way, reading.cursor) : undefined,
    jump: useCallback((cursor: string) => void jump.current("jump", cursor), []),
    toEnd: () => {
      asked.current += 1; // a page still on its way is no longer wanted
      setReading(null);
      setElsewhere(null);
    },
  };
}
