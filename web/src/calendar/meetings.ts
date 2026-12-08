// The meeting cards' data and words, with no drawing: `GET /api/org/meetings` decided which card is NOW, NEXT, ENDED
// or THEN, whether the person is late, and what the countdown offers; this file reads that answer, makes the labels
// from it and the clock, and runs the countdown's actions (the app's host handler, or the signed-in web session).
//
// The types below are the generated answer (`SchemaMeetingCards`) with its optional lists filled in by `normalise`.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import type { SchemaMeetingCard, SchemaMeetingCards } from "@/api/client";
import { keys } from "@/api/keys";
import { token } from "@/api/token";
import { t } from "@/i18n";
import { clock, dateLabel, dayKey } from "@/layout/agendaModel";
import { spanText } from "@/layout/calendarModel";
import { host as menuBarHost, postToHost } from "@/layout/menuBarHost";
import { conferenceLink, conferenceProvider } from "@/lib/conferenceLink";
import { openLink } from "@/lib/openLink";

export type Act = "join" | "late" | "decline" | "ended" | "gonext" | "extend" | "mute" | "skip";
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
  kind: "now" | "next" | "ended" | "then";
  event: CardEvent;
  late?: boolean;
  relation?: "back_to_back" | "overlap" | null;
  guests: GuestGroups;
  can: Act[];
};
export type Countdown = { id: string; rev: number; muted: boolean; skip: boolean };
export type MeetingCards = {
  v: 1;
  now: string;
  timezone?: string | null;
  first: MeetingCard | null;
  then: MeetingCard | null;
  web_label?: string | null;
  web_today?: string | null;
  countdown_target?: number | null;
  countdown?: Countdown | null;
  problem?: string | null;
  fix?: string | null;
};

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
    response = await fetch(
      new Request(new URL("/api/org/meetings", window.location.origin), {
        signal: late.signal,
        cache: "no-store",
        headers: { Authorization: `Bearer ${token() ?? ""}` },
      }),
    );
  } catch (error) {
    if (late.signal.aborted && !signal.aborted) throw new Error(t("calendar.meetingsLate"));
    throw error;
  } finally {
    window.clearTimeout(timer);
    signal.removeEventListener("abort", stop);
  }
  if (!response.ok) throw new Error(t("calendar.meetingsFailed", { status: response.status }));
  return normalise((await response.json()) as SchemaMeetingCards);
}

const full = (card: SchemaMeetingCard | null): MeetingCard | null =>
  card && {
    ...card,
    event: card.event as CardEvent,
    can: card.can ?? [],
    guests: {
      accepted: card.guests.accepted ?? [],
      tentative: card.guests.tentative ?? [],
      pending: card.guests.pending ?? [],
      declined: card.guests.declined ?? [],
      unknown: card.guests.unknown ?? [],
      you: card.guests.you ?? null,
    },
  };

/** The generated answer with its optional lists filled in, so the cards never test for them. */
export function normalise(cards: SchemaMeetingCards): MeetingCards {
  // biome-ignore lint/suspicious/noThenProperty: `then` is the answer's own field (the card after the first)
  return { ...cards, first: full(cards.first), then: full(cards.then) }; // NOSONAR: the answer's own field
}

const FAR = 30_000;
const NEAR = 10_000;
const AROUND = 15 * 60_000;

/** How soon to ask again: every 30 s, every 10 s in the 15 minutes around a start or an end. */
export function meetingsInterval(cards: MeetingCards | undefined, now = Date.now()): number {
  const edges = [cards?.first?.event, cards?.then?.event].flatMap((event) =>
    event ? [Date.parse(event.start), Date.parse(event.end)] : [],
  );
  return edges.some((edge) => Math.abs(edge - now) <= AROUND) ? NEAR : FAR;
}

/** The one meeting answer every surface draws; `enabled=false` keeps a hidden surface from asking. */
export function useMeetings(enabled = true) {
  return useQuery<MeetingCards>({
    queryKey: keys.org.meetings,
    queryFn: ({ signal }) => readMeetings(signal),
    refetchInterval: (query) => meetingsInterval(query.state.data),
    enabled,
    retry: false,
  });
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

/** The second card's label: "Then · 16:30 · in 52 min", "Then · right after this", "Then · starts in 5 min, while this one runs". */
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
  return {
    text: t("calendar.card.then", { time: clock(start, zone), when: whenText(start, now, zone) }),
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

/** The action names the page posts to the app: `late`, `extend`, `ended`, `gonext`, and `show` (the countdown window). */
export function runAttention(act: "late" | "extend" | "ended" | "gonext" | "show"): boolean {
  const host = attentionHost();
  if (!host) return false;
  try {
    host.postMessage({ type: "attention", act });
  } catch {
    return false;
  }
  return true;
}

export type Draft = { id: string; to?: string | null; subject?: string; text: string; effect?: string };
export type Pending = { act: "late" | "extend" | "decline"; minutes: 1 | 2 | 5 | 10; draft: Draft | null; rev: number };
export const MINUTES = [1, 2, 5, 10] as const;
type AttentionAnswer = { status: number; body: { error?: string; draft?: Draft; object?: { rev: number } | null } };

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

/**
 * What a card's buttons do. In the Heinzel app the host runs the countdown (`attention` message); in a browser the
 * signed-in session asks the server (`attention-web-act`), which settles it the way a paired device's signed
 * action does: a message or a decline is drafted first and sent only after `approve`.
 */
export function useCountdownActs(cards: MeetingCards | undefined) {
  const queries = useQueryClient();
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<"failed" | "changed" | null>(null);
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
      else if (answer.status !== 200) setProblem("failed");
      return answer.status === 200 ? answer : null;
    } catch {
      setProblem("failed");
      return null;
    } finally {
      setBusy(false);
      void refresh();
    }
  };

  /** Starts an act. In the app: posted to the host. In a browser: drafts a message for late, extend and decline. */
  const run = async (act: "late" | "extend" | "decline" | "ended" | "gonext", minutes: 1 | 2 | 5 | 10 = 5) => {
    setSent(false);
    if (host && act !== "decline") {
      runAttention(act);
      window.setTimeout(() => void refresh(), 800);
      return;
    }
    if (!countdown) return;
    const drafting = act === "late" || act === "extend" || act === "decline";
    const answer = await settle({
      id: countdown.id,
      rev: countdown.rev,
      act,
      ...(act === "late" || act === "extend" ? { minutes } : {}),
    });
    if (!answer) return;
    if (drafting && answer.body.draft)
      setPending({ act, minutes, draft: answer.body.draft, rev: answer.body.object?.rev ?? countdown.rev });
    else setSent(true);
  };

  const approve = async () => {
    if (!pending?.draft || !countdown) return;
    const answer = await settle({ id: countdown.id, rev: pending.rev, act: "approve", draft: pending.draft.id });
    if (answer) {
      setPending(null);
      setSent(true);
    }
  };

  const toggle = async (act: "mute" | "skip", on: boolean) => {
    if (!countdown) return;
    await settle({ id: countdown.id, rev: countdown.rev, act, on });
  };

  return {
    /** Whether the buttons can act: the app's host, or a countdown the signed-in session may answer. */
    canAct: host || countdown !== null,
    host,
    pending,
    busy,
    problem,
    sent,
    run,
    approve,
    toggle,
    dismiss: () => setPending(null),
    rechoose: (minutes: 1 | 2 | 5 | 10) =>
      pending ? run(pending.act === "decline" ? "decline" : pending.act, minutes) : undefined,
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
  offline: boolean;
};

/** The cards, the clock and the countdown's actions of one surface. */
export function useMeetingState(enabled = true): MeetingState {
  const query = useMeetings(enabled);
  const now = useClock();
  const acts = useCountdownActs(query.data);
  return { query, cards: query.data, now, acts, offline: query.isError && query.data !== undefined };
}
