// The meeting cards' data and words, with no drawing: `GET /api/org/meetings` decided which card is NOW, NEXT, ENDED
// or THEN, whether the person is late, and what the countdown offers; this file reads that answer, makes the labels
// from it and the clock, and runs the countdown's actions (the app's host handler, or the signed-in web session).
//
// The types below are the generated answer (`SchemaMeetingCards`) with its optional lists filled in by `normalise`.

import { type QueryClient, queryOptions, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { afresh } from "@/api/afresh";
import type {
  SchemaAfter,
  SchemaChain,
  SchemaChanged,
  SchemaChoice,
  SchemaLongRun,
  SchemaMeetingCard,
  SchemaMeetingCards,
  SchemaOption,
  SchemaOverlap,
  SchemaPrice,
  SchemaSaved,
} from "@/api/client";
import { keys } from "@/api/keys";
import { readInTurn } from "@/api/readTurns";
import { ReadError, standing } from "@/api/standing";
import { token } from "@/api/token";
import { t } from "@/i18n";
import { clock, dateLabel, dayKey } from "@/layout/agendaModel";
import { spanText } from "@/layout/calendarModel";
import { host as menuBarHost, postToHost } from "@/layout/menuBarHost";
import { conferenceLink, conferenceProvider } from "@/lib/conferenceLink";
import { openLink } from "@/lib/openLink";

/** One act of the row, as the server decided it: which, in which order, and which one is the filled button. */
/** What the server says while no calendar is connected, which is no fault: there is one to connect. */
export const notConnected = (problem: string | null | undefined): boolean =>
  !!problem && /^No calendar connected/.test(problem);

export type Choice = Required<SchemaChoice>;
export type Act = Choice["act"];
export type Answer = "accepted" | "declined" | "tentative" | "pending";
export type Invitee = { name?: string | null; email?: string | null; response?: Answer | null; optional?: boolean };
export type CardEvent = {
  id: string;
  calendar_id?: string | null;
  title: string;
  start: string;
  end: string;
  all_day: boolean;
  organizer?: { name?: string | null; email?: string | null } | null;
  organized_by_user?: boolean;
  attendees?: Invitee[];
  response?: Answer | null;
  conference_url?: string | null;
  url?: string | null;
  location?: string | null;
  rooms?: string[];
  description?: string | null;
  private?: boolean;
  withheld?: string[];
  /** What sort of entry; only `default` and `from_gmail` are meetings. Missing means `default`. */
  kind?: "default" | "focus_time" | "out_of_office" | "working_location" | "task" | "birthday" | "from_gmail";
  /** Where the user works in this entry's span; only on kind `working_location`, absent from older connectors. */
  working_location?: { type: "home" | "office" | "custom"; label?: string | null } | null;
  /** The entry's color as `#rrggbb`, and its name; absent keeps the plain look. */
  color?: string | null;
  color_label?: string | null;
};
export type GuestGroups = {
  accepted: string[];
  tentative: string[];
  pending: string[];
  declined: string[];
  unknown: string[];
  you?: number | null;
};
export type MeetingCard = {
  kind: "now" | "next" | "ended" | "then" | "asked";
  event: CardEvent;
  /** Where it is as one short line, from hz's one formatter; `event.location` is the full text. */
  where?: string | null;
  late?: boolean;
  relation?: "back_to_back" | "overlap" | null;
  guests: GuestGroups;
  choices: Choice[];
};
export type Price = SchemaPrice;
export type Countdown = {
  id: string;
  rev: number;
  muted: boolean;
  skip: boolean;
  going?: boolean;
  pause?: boolean;
  go_at?: number | null;
  /** What follows the running meeting, by the calendar's own types. */
  after?: SchemaAfter | null;
  /** What 5, 10 and 15 more minutes cost; empty while nothing can be made longer. */
  prices?: Price[];
  extended?: number;
  /** What follows the next meeting without a break. */
  then?: SchemaChain | null;
  /** The running meeting's own end while the next one starts before it: the target is then when to leave. */
  runs_until?: number | null;
  /** For a minute after a stay-longer that needed no preview: what goes to whom, and what moves. */
  followed?: string | null;
};
export type OverlapOption = Omit<SchemaOption, "choices" | "rev"> & { choices: Choice[]; rev: number };
/** Accepted meetings that overlap: which one do you go to, asked or answered. */
export type Overlap = Omit<SchemaOverlap, "options" | "ask"> & {
  ask: "now" | "quiet" | null;
  options: OverlapOption[];
};
export type MeetingCards = {
  v: 1;
  now: string;
  timezone?: string | null;
  first: MeetingCard | null;
  then: MeetingCard | null;
  /** Not answered, or maybe, before the next settled meeting: named as such, never as the next one. */
  asked: MeetingCard | null;
  /** Invitations without an answer until the end of tomorrow. */
  unanswered: number;
  answerable: boolean;
  web_label?: string | null;
  web_today?: string | null;
  countdown_target?: number | null;
  countdown?: Countdown | null;
  saved?: SchemaSaved | null;
  overlap?: Overlap | null;
  long_run?: SchemaLongRun | null;
  notice?: SchemaChanged | null;
  /** The invitations of the next days without an answer. */
  invitations?: SchemaMeetingCards["invitations"];
  /** How this week's meetings ended, once there is something to say. */
  week?: SchemaMeetingCards["week"];
  problem?: string | null;
  fix?: string | null;
  /** Since when (epoch seconds) a calendar can't be read; `every` when none can. */
  unread?: { since: number | null; every: boolean } | null;
};

/** The quiet line where the screen would look free: that a calendar can't be read, and since when. */
export function unreadText(cards: MeetingCards): string | null {
  if (!cards.unread) return null;
  const { since, every } = cards.unread;
  if (since === null) return t(every ? "calendar.unread.never" : "calendar.unread.oneNever");
  const zone = cards.timezone ?? null;
  const today = dayKey(new Date(cards.now), zone);
  const at = new Date(since * 1000);
  const day = dayKey(at, zone);
  const time = day === today ? clock(at, zone) : `${dateLabel(day)} ${clock(at, zone)}`;
  return t(every ? "calendar.unread.since" : "calendar.unread.oneSince", { time });
}

/** How long the meetings may take before the cards say so instead of "Loading" (owner report of 2026-12-08). */
export const MEETINGS_TIMEOUT = 20_000;

/** `GET /api/org/meetings`, given up after `MEETINGS_TIMEOUT` with a reason. */
async function readMeetings(signal: AbortSignal): Promise<MeetingCards> {
  const late = new AbortController();
  const timer = window.setTimeout(() => late.abort(), MEETINGS_TIMEOUT);
  const stop = () => late.abort();
  signal.addEventListener("abort", stop);
  let response: Response;
  try {
    response = await readInTurn(
      new Request(new URL("/api/org/meetings", window.location.origin), {
        signal: late.signal,
        cache: "no-store",
        headers: { Authorization: `Bearer ${token() ?? ""}`, ...afresh() },
      }),
    );
  } catch (error) {
    if (late.signal.aborted && !signal.aborted) throw new Error(t("calendar.meetingsLate"));
    throw error;
  } finally {
    window.clearTimeout(timer);
    signal.removeEventListener("abort", stop);
  }
  if (!response.ok) throw new ReadError(response.status, t("calendar.meetingsFailed", { status: response.status }));
  return normalise((await response.json()) as SchemaMeetingCards);
}

/** The text of each word the server names; the Mac and iPhone apps have the same ones (`AttentionWords`). */
export const WORDS = {
  join: "calendar.act.join",
  no_link: "calendar.act.no_link",
  onmyway: "calendar.act.onmyway",
  start: "calendar.act.start",
  late: "calendar.act.late",
  stay: "calendar.act.stay",
  extend: "calendar.act.extend",
  ended: "calendar.act.ended",
  decline: "calendar.act.decline",
  mute: "calendar.act.mute",
  hide: "calendar.act.hide",
  directions: "calendar.act.directions",
  arrived: "calendar.act.arrived",
  tell: "calendar.act.tell",
  back: "calendar.act.back",
  accept: "calendar.act.accept",
  maybe: "calendar.act.maybe",
  decline_invitation: "calendar.act.decline_invitation",
  break: "calendar.act.break",
  break_late: "calendar.act.break_late",
  focus: "calendar.act.focus",
  accept_join: "calendar.act.accept_join",
  accept_onmyway: "calendar.act.accept_onmyway",
  choose: "calendar.act.choose",
  choose_instead: "calendar.act.choose_instead",
  stay_here: "calendar.act.stay_here",
  rejoin: "calendar.act.rejoin",
  join_still: "calendar.act.join_still",
  join_late: "calendar.act.join_late",
  leave: "calendar.act.leave",
} as const satisfies Record<Choice["word"], string>;

/** A row as the server decided it; a word this page has no text for belongs to a newer server and is left out. */
const known = (choices: SchemaChoice[] | undefined): Choice[] =>
  (choices ?? [])
    .filter((choice) => choice.word in WORDS)
    .map((choice) => ({
      ...choice,
      more: choice.more ?? false,
      primary: choice.primary ?? false,
      enabled: choice.enabled ?? true,
      tells: choice.tells ?? false,
      accept: choice.accept ?? false,
    }));

const full = (card: SchemaMeetingCard | null | undefined): MeetingCard | null =>
  card
    ? {
        ...card,
        event: card.event as CardEvent,
        choices: known(card.choices),
        guests: {
          accepted: card.guests.accepted ?? [],
          tentative: card.guests.tentative ?? [],
          pending: card.guests.pending ?? [],
          declined: card.guests.declined ?? [],
          unknown: card.guests.unknown ?? [],
          you: card.guests.you ?? null,
        },
      }
    : null;

/** The generated answer with its optional lists filled in, so the cards never test for them. */
export function normalise(cards: SchemaMeetingCards): MeetingCards {
  return {
    ...cards,
    first: full(cards.first),
    // biome-ignore lint/suspicious/noThenProperty: `then` is the answer's own field (the card after the first)
    then: full(cards.then), // NOSONAR: the answer's own field
    asked: full(cards.asked),
    overlap: cards.overlap
      ? {
          ...cards.overlap,
          ask: cards.overlap.ask ?? null,
          options: cards.overlap.options.map((option) => ({
            ...option,
            rev: option.rev ?? 0,
            choices: known(option.choices),
          })),
        }
      : null,
    unanswered: cards.unanswered ?? 0,
    answerable: cards.answerable ?? false,
  }; // NOSONAR: the answer's own field
}

const FAR = 30_000;
const NEAR = 10_000;
const AROUND = 15 * 60_000;

/** How soon to ask again: every 30 s, every 10 s in the 15 minutes around a start or an end. */
export function meetingsInterval(cards: MeetingCards | undefined, now = Date.now()): number {
  const edges = [cards?.first?.event, cards?.then?.event, cards?.asked?.event].flatMap((event) =>
    event ? [Date.parse(event.start), Date.parse(event.end)] : [],
  );
  return edges.some((edge) => Math.abs(edge - now) <= AROUND) ? NEAR : FAR;
}

const meetings = queryOptions<MeetingCards>({
  queryKey: keys.org.meetings,
  queryFn: ({ signal }) => readMeetings(signal),
  retry: false,
});

/** Ask before a surface is drawn: the first one takes the answer over, also while it is still on its way. */
export const askMeetings = (client: QueryClient): void => void client.prefetchQuery(meetings);

/** The one meeting answer every surface draws; `enabled=false` keeps a hidden surface from asking. */
export function useMeetings(enabled = true) {
  return useQuery({ ...meetings, refetchInterval: (query) => meetingsInterval(query.state.data), enabled });
}

/** The client clock at `interval` resolution. */
export function useClock(interval = 15_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), interval);
    return () => window.clearInterval(id);
  }, [interval]);
  return now;
}

const minutesBetween = (from: number, to: number) => Math.max(0, Math.round((to - from) / 60_000));

/** "12 min left", "Started 3 min ago", "in 40 min": the words of a span in the reader's language. */
export const spanBetween = (from: number, to: number) => spanText(minutesBetween(from, to));

export type Label = { text: string; tone: "ink" | "warn" };

/** The first card's label: "Now · 12 min left", "Ended · 2 min ago", "Next · in 40 min", "Next · tomorrow 09:30". */
/** An invitation this close is marked: it pops up only once the meeting is over. */
export const SOON_MS = 30 * 60_000;

/** That it starts within half an hour, or has begun; null for one further away. */
export function soonText(start: number, now: number): string | null {
  if (start <= now) return t("calendar.invite.begun");
  return start - now <= SOON_MS ? t("calendar.startsIn", { span: spanBetween(now, start) }) : null;
}

export function cardLabel(card: MeetingCard, now: number, cards: MeetingCards): Label {
  const start = Date.parse(card.event.start);
  const end = Date.parse(card.event.end);
  const zone = cards.timezone ?? null;
  if (card.kind === "now") {
    const left = Math.max(0, Math.ceil((end - now) / 60_000));
    if (card.late) return { text: t("calendar.card.nowLate", { span: spanBetween(start, now) }), tone: "warn" };
    // With the countdown off nothing says "late"; the start is still told.
    if (!cards.countdown && now - start < 15 * 60_000 && now >= start)
      return { text: t("calendar.card.nowStarted", { span: spanBetween(start, now) }), tone: "ink" };
    return {
      text: t("calendar.card.now", { left: t("calendar.left", { span: spanText(left) }) }),
      tone: left < 5 ? "warn" : "ink",
    };
  }
  if (card.kind === "asked") {
    const when = start <= now ? t("calendar.card.now_") : whenText(start, now, zone);
    return {
      text: t(card.event.response === "tentative" ? "calendar.card.maybeAt" : "calendar.card.asked", { when }),
      tone: card.event.response === "pending" && start - now <= SOON_MS ? "warn" : "ink",
    };
  }
  if (card.kind === "ended") return { text: t("calendar.card.ended", { span: spanBetween(end, now) }), tone: "ink" };
  return { text: t("calendar.card.next", { when: whenText(start, now, zone) }), tone: "ink" };
}

/** "in 40 min" within the day, "tomorrow 09:30", else "Thu 9 Nov 09:30". */
function whenText(start: number, now: number, zone: string | null): string {
  const today = dayKey(now, zone);
  const day = dayKey(start, zone);
  if (day === today) return t("calendar.startsIn", { span: spanBetween(now, start) });
  const time = clock(start, zone);
  const tomorrow = dayKey(now + 24 * 3_600_000, zone);
  if (day === tomorrow) return t("calendar.card.nextTomorrow", { time });
  return t("calendar.card.nextOn", { day: dateLabel(day), time });
}

/** The second card's label: "Then · 16:30 · in 52 min", "Then · tomorrow 14:00", "Then · right after this", "Then · starts in 5 min, while this one runs". */
export function thenLabel(card: MeetingCard, first: MeetingCard | null, now: number, cards: MeetingCards): Label {
  const start = Date.parse(card.event.start);
  if (card.relation === "back_to_back") return { text: t("calendar.card.thenRight"), tone: "warn" };
  if (card.relation === "overlap")
    return {
      text: t("calendar.card.thenOverlap", { span: spanBetween(now, start) }),
      tone: "warn",
    };
  void first;
  const zone = cards.timezone ?? null;
  const when = whenText(start, now, zone);
  // Another day comes with its time ("tomorrow 14:00"); only "in 52 min" needs the clock beside it.
  const today = dayKey(start, zone) === dayKey(now, zone);
  return {
    text: today ? t("calendar.card.then", { time: clock(start, zone), when }) : t("calendar.card.thenDay", { when }),
    tone: "ink",
  };
}

/** "7 guests · 4 accepted · 2 declined"; a part that is zero is left out. */
export function guestLine(groups: GuestGroups): string {
  const total =
    groups.accepted.length +
    groups.tentative.length +
    groups.pending.length +
    groups.declined.length +
    groups.unknown.length;
  if (total === 0) return "";
  return [
    t("calendar.card.guestCount", { count: total }),
    groups.accepted.length ? t("calendar.card.guestAccepted", { count: groups.accepted.length }) : "",
    groups.declined.length ? t("calendar.card.guestDeclined", { count: groups.declined.length }) : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

/** The guests of a meeting the server did not group (a row picked from the week): by answer, one entry per address. */
export function groupGuests(event: CardEvent): GuestGroups {
  const seen = new Map<string, Invitee>();
  for (const guest of event.attendees ?? []) {
    const key = (guest.email ?? "").toLowerCase() || (guest.name ?? "").toLowerCase();
    if (key && !seen.has(key)) seen.set(key, guest);
  }
  const groups: GuestGroups = { accepted: [], tentative: [], pending: [], declined: [], unknown: [] };
  const guests = [...seen.values()];
  const known = guests.some((guest) => guest.response);
  for (const guest of guests) {
    const name = (guest.name || guest.email || "").trim();
    if (!name) continue;
    const answer = guest.response ?? "pending";
    groups[known ? answer : "unknown"].push(name);
  }
  return groups;
}

/** Where "Open in <Calendar>" goes for a card: the event's own page, else today's day view; https only. */
export function eventLink(card: MeetingCard | null, cards: MeetingCards | undefined): string | null {
  return httpsOnly(card?.event.url) ?? httpsOnly(cards?.web_today);
}

export function httpsOnly(value: string | null | undefined): string | null {
  const link = conferenceLink(value);
  return link?.startsWith("https:") ? link : null;
}

/** "Join Zoom", "Join Google Meet", "Join". */
export function joinText(url: string | null | undefined): string {
  const provider = conferenceProvider(url);
  return provider ? t("calendar.card.joinTo", { provider }) : t("calendar.card.join");
}

// ---- the countdown's actions --------------------------------------------------------------------------------------

type AttentionHost = { postMessage: (message: unknown) => void };
type AttentionWindow = Window & { webkit?: { messageHandlers?: { heinzelAttention?: AttentionHost } } };

/** The Heinzel app's `heinzelAttention` handler (it runs the countdown itself), or null in a browser tab. */
export function attentionHost(): AttentionHost | null {
  const handler = (window as AttentionWindow).webkit?.messageHandlers?.heinzelAttention;
  return handler && typeof handler.postMessage === "function" ? handler : null;
}

/** The acts the app's countdown window runs itself, in every version of the app: it shows the message to approve. */
const HOSTED: readonly string[] = ["late", "extend", "ended"];

/** What the page posts to the app: an act its window runs, `show` (the window), or `refresh` (an act was sent here).
 * An act names the countdown its card was drawn for, so the app never runs it on another one. */
export function runAttention(act: string, target?: Target): boolean {
  const host = attentionHost();
  if (!host) return false;
  try {
    // The app answers with a promise in some windows; an older app refuses an act it does not know.
    void Promise.resolve(host.postMessage({ type: "attention", act, ...(target ? named(target) : {}) })).catch(
      () => undefined,
    );
  } catch {
    return false;
  }
  return true;
}

export type Draft = { id: string; to?: string | null; subject?: string; text: string; effect?: string };
type Minutes = number;
/** What an act names: the countdown's object, or one of several meetings at one time. */
export type Target = { id: string; rev: number };
/** A choice opened on the card `on`: its minutes, and the message the server prepared, when someone is told. */
export type Pending = { choice: Choice; on: string; minutes: Minutes; draft: Draft | null; target: Target };
/** The minutes to choose from: longer has its price for each. */
export const MINUTES = { late: [1, 2, 5, 10], extend: [5, 10, 15] } as const;

export const peopleText = (count: number) =>
  count === 1 ? t("calendar.price.one") : t("calendar.price.many", { count: Math.max(count, 2) });

/** What one stay-longer costs, in one line: "10 min longer: Supplier review waits 5 min, 4 people." */
export function priceText(price: Price): string {
  return t(`calendar.price.${price.costs}`, {
    minutes: price.minutes,
    takes: price.takes ?? 0,
    title: price.title ?? t("calendar.after.private"),
    people: peopleText(price.people ?? 0),
  });
}

/** What comes after the running meeting, in one line. */
export function afterText(after: SchemaAfter, zone: string | null): string {
  const line = afterLine(after, zone);
  // Known only from an old read of a calendar that can't be read now: it may have moved.
  return after.as_of ? t("calendar.after.asOf", { line, time: after.as_of }) : line;
}

function afterLine(after: SchemaAfter, zone: string | null): string {
  const at = (epoch: number | null | undefined) => (epoch ? clock(epoch * 1000, zone) : "");
  if (after.kind === "last")
    return after.tomorrow
      ? t("calendar.after.lastWith", { title: after.tomorrow.title, start: at(after.tomorrow.start) })
      : t("calendar.after.last");
  const title = after.title ?? t("calendar.after.private");
  return t(`calendar.after.${after.kind}`, { title, start: at(after.start), end: at(after.end) });
}

/** What just happened to a meeting you were shown, and which one counts instead. */
export function noticeText(notice: SchemaChanged, zone: string | null): string {
  const said =
    notice.kind === "cancelled"
      ? t("calendar.notice.cancelled", { title: notice.title })
      : t("calendar.notice.moved", {
          title: notice.title,
          was: clock(notice.was * 1000, zone),
          start: clock((notice.start ?? notice.was) * 1000, zone),
        });
  return notice.instead ? `${said} ${t("calendar.notice.instead", { title: notice.instead })}` : said;
}

/** "This week: 14 of 17 meetings ended in time, 35 min given back, 2 unknown." No score, no blame. */
export function weekText(week: NonNullable<SchemaMeetingCards["week"]>): string {
  const ended = [
    t("calendar.week.ended", { inTime: week.in_time, meetings: week.meetings }),
    week.given > 0 ? t("calendar.week.given", { minutes: week.given }) : null,
    week.unknown > 0 ? t("calendar.week.unknown", { count: week.unknown }) : null,
  ].filter((part): part is string => part !== null);
  const joined = week.joined > 0 ? ` ${t("calendar.week.joined", { onTime: week.on_time, joined: week.joined })}` : "";
  return `${ended.join(", ")}.${joined}`;
}

/** "7 min back for 5 people.", said once after a meeting was ended early. */
export const savedText = (saved: SchemaSaved) =>
  saved.people > 1
    ? t("calendar.saved", { minutes: saved.minutes, people: peopleText(saved.people) })
    : t("calendar.saved.alone", { minutes: saved.minutes });
type AttentionAnswer = {
  status: number;
  /** `unsure`: it was handed over and nobody knows whether it went out, so no button sends it again. */
  body: { error?: string; draft?: Draft; object?: { id: string; rev: number } | null; unsure?: boolean };
};
/** What went wrong with an act: a word of ours, or why nothing was sent, in the server's own words. */
export type Problem = "failed" | "changed" | { said: string };

async function webAct(request: Record<string, unknown>): Promise<AttentionAnswer> {
  const response = await fetch(
    new Request(new URL("/api/org/attention-web-act", window.location.origin), {
      method: "POST",
      headers: { Authorization: `Bearer ${token() ?? ""}`, "Content-Type": "application/json" },
      body: JSON.stringify({ body: JSON.stringify(request) }),
    }),
  );
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return (await response.json()) as AttentionAnswer;
}

const named = ({ id, rev }: Target): Target => ({ id, rev });
const timed = (act: Act) => act === "late" || act === "extend";

/**
 * What a card's buttons do: exactly the act the server offered. In the Heinzel app its countdown window runs the acts
 * it has a preview for; everything else goes through the signed-in session (`attention-web-act`), which settles it the
 * way a paired device's signed action does: what tells someone is drafted first and sent only after `approve`.
 */
export function useCountdownActs(cards: MeetingCards | undefined) {
  const queries = useQueryClient();
  const [pending, setPending] = useState<Pending | null>(null);
  const [on, setOn] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [sent, setSent] = useState(false);
  const host = attentionHost() !== null;
  const countdown = cards?.countdown ?? null;
  const refresh = useCallback(() => queries.invalidateQueries({ queryKey: keys.org.meetings }), [queries]);

  const settle = async (request: Record<string, unknown>): Promise<AttentionAnswer | null> => {
    setBusy(true);
    setProblem(null);
    try {
      const answer = await webAct(request);
      if (answer.status === 409) setProblem("changed");
      else if (answer.status !== 200)
        setProblem([502, 503].includes(answer.status) && answer.body.error ? { said: answer.body.error } : "failed");
      return answer;
    } catch {
      setProblem("failed");
      return null;
    } finally {
      setBusy(false);
      void refresh();
      runAttention("refresh");
    }
  };

  const send = async (
    choice: Choice,
    where: string,
    minutes: Minutes,
    target: Target | null = countdown,
    about?: number,
  ) => {
    if (!target) return;
    const price = choice.act === "extend" ? countdown?.prices?.find((one) => one.minutes === minutes) : undefined;
    const answer = await settle({
      id: target.id,
      rev: target.rev,
      act: choice.act,
      ...(timed(choice.act) ? { minutes } : {}),
      // What the line above the button said it does at once: hz does nothing else without showing it.
      ...(price?.key ? { until: price.until, key: price.key } : {}),
      ...(choice.accept ? { accept: true } : {}),
      ...(choice.act === "choose" && about !== undefined ? { about } : {}),
    });
    const asked = { choice, on: where, minutes, draft: null, target };
    if (answer?.status !== 200) reshow(answer, asked);
    else if (answer.body.draft) setPending({ ...asked, draft: answer.body.draft });
    else {
      setPending(null);
      setSent(true);
    }
  };

  /** Not sent, and here is what to approve now: the same message to try again, or what it would say and do instead. */
  const reshow = (answer: AttentionAnswer | null, asked: Pending) => {
    const { draft, object, unsure } = answer?.body ?? {};
    if (unsure) return setPending(null);
    if (!draft || !object) return;
    const on = asked.on === asked.target.id ? object.id : asked.on;
    setOn(on);
    setPending({ ...asked, on, draft, target: { id: object.id, rev: object.rev } });
  };

  /** Runs a choice of the card `where`: drafts what tells someone, asks for the minutes of a silent extend. */
  const run = async (choice: Choice, where: string, minutes: Minutes = 5) => {
    setSent(false);
    setProblem(null);
    setPending(null);
    setOn(where);
    if (host && HOSTED.includes(choice.act)) {
      runAttention(choice.act, countdown ?? undefined);
      window.setTimeout(() => void refresh(), 800);
      return;
    }
    if (choice.act === "extend" && !choice.tells) {
      if (countdown) setPending({ choice, on: where, minutes, draft: null, target: countdown });
      return;
    }
    await send(choice, where, minutes);
  };

  /** Runs a choice of one of several meetings at one time, named by its own id; nothing here is the app window's. */
  const runOn = async (choice: Choice, target: Target, about: number, minutes?: Minutes) => {
    setSent(false);
    setPending(null);
    setOn(target.id);
    await send(choice, target.id, minutes ?? 5, target, about);
  };

  const approve = async () => {
    if (!pending) return;
    if (!pending.draft) return send(pending.choice, pending.on, pending.minutes, pending.target);
    const answer = await settle({ ...named(pending.target), act: "approve", draft: pending.draft.id });
    if (answer?.status === 200) {
      setPending(null);
      setSent(true);
      return;
    }
    reshow(answer, pending);
  };

  const toggle = async (act: "mute" | "skip", value: boolean) => {
    if (!countdown) return;
    await settle({ id: countdown.id, rev: countdown.rev, act, on: value });
  };

  return {
    /** Whether the buttons can act: the app's host, or a countdown the signed-in session may answer. */
    canAct: host || countdown !== null,
    host,
    pending,
    /** The event whose card was acted on last: its message and what became of it stand there. */
    on,
    busy,
    problem,
    sent,
    run,
    runOn,
    approve,
    toggle,
    dismiss: () => setPending(null),
    rechoose: (minutes: Minutes) =>
      pending?.draft && pending.choice.tells
        ? send(pending.choice, pending.on, minutes, pending.target)
        : setPending((held) => (held ? { ...held, minutes, draft: null } : held)),
  };
}

/** Opens an https link in the default browser: through the menu bar window's host when there is one. */
export function openUrl(url: string): void {
  if (menuBarHost()) postToHost({ type: "open-url", url });
  else void openLink(url);
}

export type MeetingState = {
  query: ReturnType<typeof useMeetings>;
  cards: MeetingCards | undefined;
  now: number;
  acts: ReturnType<typeof useCountdownActs>;
  /** The cards are not fresh: they stay readable, nothing acts on them. */
  offline: boolean;
  /** Since when, in milliseconds; null while they are fresh. */
  since: number | null;
};

/** The cards, the clock and the countdown's actions of one surface. */
export function useMeetingState(enabled = true): MeetingState {
  const query = useMeetings(enabled);
  const now = useClock();
  const acts = useCountdownActs(query.data);
  const { since, shown } = standing(query);
  return { query, cards: shown ? query.data : undefined, now, acts, offline: since !== null, since };
}
