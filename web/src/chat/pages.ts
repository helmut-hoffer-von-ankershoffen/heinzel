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
  /** Where one page ends and the next begins: there the stretch can be shortened again. */
  seams: Seam[];
};

/** Before the message `seq`: how to read on from there once the messages on one of its sides were let go. */
type Seam = { seq: number; earlier: string | null; later: string | null };

const stretch = (page: Page): Stretch => ({
  messages: page.messages ?? [],
  left: page.set_aside ?? [],
  earlier: page.earlier_cursor ?? null,
  later: page.next_cursor ?? null,
  seams: [],
});

/** `before` with `after` behind it; where both have a message, `after` was read later and counts. */
export function followed(before: Stretch, after: Stretch): Stretch {
  const seam = after.messages[0]?.seq;
  if (seam === undefined) return { ...before, later: after.later };
  const messages = before.messages.filter((message) => message.seq < seam);
  if (!messages.length) return after;
  const known = new Set(messages.map((message) => message.id));
  // Where both had some, the page before is no whole one any more: what follows it can't be read by its cursor.
  const whole = messages.length === before.messages.length;
  return {
    messages: [...messages, ...after.messages],
    left: [...before.left.filter((id) => known.has(id)), ...after.left],
    earlier: before.earlier,
    later: after.later,
    seams: [
      ...before.seams.filter(({ seq }) => seq < seam),
      { seq: seam, earlier: after.earlier, later: whole ? before.later : null },
      ...after.seams,
    ],
  };
}

/** About so many messages stay in the page; the browser gets slow with thousands. */
export const MOST = 300;

/**
 * `shown` without its messages furthest from the side where the person reads on, as far as `mayGo` lets them. What was
 * let go is read again when somebody comes back to it.
 */
export function shortened(shown: Stretch, reads: "earlier" | "later", mayGo: (seqs: number[]) => boolean): Stretch {
  let now = shown;
  while (now.messages.length > MOST) {
    const cuts = now.seams.filter((seam) => (reads === "earlier" ? seam.later : seam.earlier));
    const cut = reads === "earlier" ? cuts.at(-1) : cuts[0];
    if (!cut) break;
    const stays = now.messages.filter(({ seq }) => (reads === "earlier" ? seq < cut.seq : seq >= cut.seq));
    const kept = new Set(stays);
    if (!mayGo(now.messages.filter((message) => !kept.has(message)).map(({ seq }) => seq))) break;
    const known = new Set(stays.map(({ id }) => id));
    now = {
      messages: stays,
      left: now.left.filter((id) => known.has(id)),
      earlier: reads === "earlier" ? now.earlier : cut.earlier,
      later: reads === "earlier" ? cut.later : now.later,
      seams: now.seams.filter(({ seq }) => (reads === "earlier" ? seq < cut.seq : seq > cut.seq)),
    };
  }
  return now;
}

/** What a page is opened around: a message by its number, or the first one from a moment on. */
export type Place = { place: number } | { at: string };

/** What is shown once hz told its newest messages again; it starts over when some between the two were never read. */
export function renewed(shown: Stretch | null, newest: Page): Stretch {
  const now = stretch(newest);
  const last = shown?.messages.at(-1)?.seq;
  const first = now.messages[0]?.seq;
  return shown && last !== undefined && first !== undefined && last >= first ? followed(shown, now) : now;
}

/** What of the talk its person went back from, as one word to compare: another one, and other messages count. */
const awayOf = (talk: Pick<SchemaSessionSnapshot, "rewound"> | undefined) => JSON.stringify(talk?.rewound?.away ?? []);

/** What is asked for: the page a cursor leads to, or the one around a place. */
type Asked = { cursor: string } | Place;
type Reading = { way: "earlier" | "later" | "jump"; asked: Asked; failed: boolean };

/** Where the last jump led. `found`: a search led there, so the message is marked as what was looked for. */
type Landed = { target: number | undefined; jump: number; found: boolean };

const rowOf = (list: HTMLElement | null, seq: number | undefined) =>
  seq === undefined ? null : (list?.querySelector<HTMLElement>(`#message-${seq}`) ?? null);

/** Whether these rows may be let go: far from what is read, with nothing marked in them and the focus elsewhere. */
function mayGo(list: HTMLElement | null, seqs: number[]): boolean {
  if (!list) return true;
  const chosen = window.getSelection();
  // Text that is being marked would lose its other end.
  if (chosen && !chosen.isCollapsed && chosen.rangeCount && chosen.getRangeAt(0).intersectsNode(list)) return false;
  const box = list.getBoundingClientRect();
  const far = 2 * box.height;
  // They follow each other: the outermost say where all of them stand.
  const top = rowOf(list, seqs[0])?.getBoundingClientRect().top ?? Number.POSITIVE_INFINITY;
  const bottom = rowOf(list, seqs.at(-1))?.getBoundingClientRect().bottom ?? Number.NEGATIVE_INFINITY;
  if (bottom > box.top - far && top < box.bottom + far) return false;
  const focused = document.activeElement?.closest("[data-message-speaker]")?.id;
  return !focused || !seqs.some((seq) => `message-${seq}` === focused);
}

/** The stretch of the conversation on the screen: its end, or the one around a message that was looked for. */
export function useConversationPages(
  sessionId: string,
  newest: SchemaSessionSnapshot | undefined,
  list: RefObject<HTMLElement | null>,
) {
  const [end, setEnd] = useState<{ from: SchemaSessionSnapshot; shown: Stretch } | null>(null);
  const [elsewhere, setElsewhere] = useState<Stretch | null>(null);
  const [landed, setLanded] = useState<Landed | null>(null);
  const [reading, setReading] = useState<Reading | null>(null);
  const asked = useRef(0);
  // Kept in step while it is drawn, so that no frame shows an answer missing.
  let atEnd = end;
  let away = elsewhere;
  if (newest && end?.from !== newest) {
    atEnd = { from: newest, shown: renewed(end?.shown ?? null, newest) };
    setEnd(atEnd);
    // Gone back, or that undone: around the message that was looked for stand others now, if it is there at all.
    if (end && awayOf(end.from) !== awayOf(newest)) {
      away = null;
      setElsewhere(null);
      setLanded(null);
    }
  }
  const counts = useRef("");
  counts.current = awayOf(newest);
  const shown = away ?? atEnd?.shown ?? null;
  // What a page that was on its way joins: more may have been said meanwhile.
  const current = useRef({ atEnd, elsewhere: away, shown });
  current.current = { atEnd, elsewhere: away, shown };

  // Messages come in above, or are let go there: the one that is being read stays where the eye is.
  const held = useRef<{ seq: number; top: number; focus: boolean; first: number | undefined } | null>(null);
  const first = shown?.messages[0]?.seq;
  useLayoutEffect(() => {
    const kept = held.current;
    if (!kept || !list.current || first === kept.first) return;
    held.current = null;
    const row = rowOf(list.current, kept.seq);
    if (!row) return;
    list.current.scrollTop += row.getBoundingClientRect().top - kept.top;
    // The button that was pressed is gone with the first page: the keyboard goes on from the message it stood above.
    if (kept.focus && !list.current.contains(document.activeElement))
      row.querySelector<HTMLElement>("[data-message-time-row]")?.focus({ preventScroll: true });
  }, [first, list]);

  /** Remembers where the first message in sight stands, just before the list changes above it. */
  const hold = (messages: Messages) => {
    const box = list.current;
    const top = box?.getBoundingClientRect().top ?? 0;
    const seen = messages.find(({ seq }) => (rowOf(box, seq)?.getBoundingClientRect().bottom ?? 0) > top);
    const row = rowOf(box, seen?.seq);
    if (!row || !seen) return;
    const focus = box?.contains(document.activeElement) ?? false;
    held.current = { seq: seen.seq, top: row.getBoundingClientRect().top, focus, first: messages[0]?.seq };
  };

  const read = async (way: Reading["way"], asks: Asked, found = false) => {
    const mine = ++asked.current;
    if (found && "place" in asks && shown?.messages.some(({ seq }) => seq === asks.place)) {
      // It is here already: nothing is read, and nothing around it changes.
      setReading(null);
      setLanded({ target: asks.place, jump: mine, found });
      return;
    }
    setReading({ way, asked: asks, failed: false });
    try {
      const { data, error, response } = await api.GET("/heinzel/session", {
        params: { query: { session_id: sessionId, ...asks } },
      });
      if (!response.ok || !data) throw problem(response.status, error);
      if (data.session_id !== sessionId) throw new Error("Unexpected personal session");
      if (mine !== asked.current) return;
      if (awayOf(data) !== counts.current) return setReading(null); // read before the person went back, or after
      const page = stretch(data);
      const now = current.current;
      /** Shows it: as the conversation's end when the newest message is in it. */
      const show = (next: Stretch) => {
        const whole = next.later === null && now.atEnd ? renewed(next, now.atEnd.from) : null;
        // It starts elsewhere when more was said since than hz told: then the two are not one stretch.
        if (now.atEnd && whole && whole.messages[0]?.seq === next.messages[0]?.seq) {
          setEnd({ ...now.atEnd, shown: whole });
          setElsewhere(null);
        } else setElsewhere(next);
      };
      if (way === "jump") {
        show(page);
        setLanded({ target: data.place ?? page.messages[0]?.seq, jump: mine, found });
      } else if (now.shown) {
        const longer =
          way === "earlier" ? { ...followed(page, now.shown), earlier: page.earlier } : followed(now.shown, page);
        const next = shortened(longer, way, (seqs) => mayGo(list.current, seqs));
        if (next.messages[0] !== now.shown.messages[0]) hold(now.shown.messages);
        show(next);
      }
      setReading(null);
    } catch {
      if (mine === asked.current) setReading({ way, asked: asks, failed: true });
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
    target: landed?.found ? landed.target : undefined,
    /** The message a page was opened around, whether it was looked for or somebody went back in time. */
    around: landed?.target,
    /** Another number for each time one was looked for, also for the same message again. */
    jumped: landed?.jump,
    busy,
    way: reading?.way,
    older: shown?.earlier && !busy ? () => void read("earlier", { cursor: shown.earlier as string }) : undefined,
    hasOlder: Boolean(shown?.earlier),
    newer: away?.later && !busy ? () => void read("later", { cursor: away.later as string }) : undefined,
    hasNewer: Boolean(away?.later),
    again: reading?.failed ? () => void read(reading.way, reading.asked) : undefined,
    jump: useCallback((cursor: string) => void jump.current("jump", { cursor }, true), []),
    /** Opens the page around a place; `found`: a search led there. */
    open: useCallback((place: Place, found = false) => void jump.current("jump", place, found), []),
    toEnd: () => {
      asked.current += 1; // a page still on its way is no longer wanted
      setReading(null);
      setElsewhere(null);
      setLanded(null);
    },
  };
}
