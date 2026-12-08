// The words of one event's detail sheet, with no drawing: the time span with its zone, the guests grouped by their
// answer, the fields the calendar did not share, and the notes cut into text and safe links. EventDetail.tsx draws them.
import { addDays, clock, dateLabel, dayKey } from "@/layout/agendaModel";
import { conferenceLink } from "@/lib/conferenceLink";
import type { Answer, CardEvent, Invitee } from "./meetings";

export type Guest = { label: string; email: string | null; optional: boolean; organizer: boolean };
export type GuestGroup = { answer: Answer | "unknown"; guests: Guest[] };

/** The order of the groups: who comes first, who did not answer, who does not come; `unknown` when no one's is known. */
const ORDER: GuestGroup["answer"][] = ["accepted", "tentative", "pending", "declined", "unknown"];

/** Every guest once (by address, else by name), in groups by answer; empty groups are left out. */
export function guestGroups(event: CardEvent): GuestGroup[] {
  const seen = new Map<string, Invitee>();
  for (const guest of event.attendees ?? []) {
    const key = (guest.email ?? "").trim().toLowerCase() || (guest.name ?? "").trim().toLowerCase();
    if (key && !seen.has(key)) seen.set(key, guest);
  }
  const organizer = (event.organizer?.email ?? "").trim().toLowerCase();
  const guests = [...seen.values()];
  const known = guests.some((guest) => guest.response);
  const groups = new Map<GuestGroup["answer"], Guest[]>();
  for (const guest of guests) {
    const email = guest.email?.trim() || null;
    const label = guest.name?.trim() || email || "";
    const answer = known ? (guest.response ?? "pending") : "unknown";
    const list = groups.get(answer) ?? [];
    list.push({
      label,
      email: email && email !== label ? email : null,
      optional: Boolean(guest.optional),
      organizer: Boolean(organizer) && email?.toLowerCase() === organizer,
    });
    groups.set(answer, list);
  }
  // Required guests before optional ones; otherwise the vendor's order stays.
  return ORDER.flatMap((answer) => {
    const list = groups.get(answer);
    return list ? [{ answer, guests: [...list].sort((a, b) => Number(a.optional) - Number(b.optional)) }] : [];
  });
}

export const guestCount = (groups: GuestGroup[]) => groups.reduce((sum, group) => sum + group.guests.length, 0);

export type Field = "description" | "attendees" | "location" | "rooms" | "conference";
const FIELDS: Field[] = ["location", "rooms", "conference", "attendees", "description"];

/** The fields the calendar left out on purpose, in the sheet's order; a private event never shares its notes. */
export function withheldFields(event: CardEvent): Field[] {
  const named = new Set(event.withheld ?? []);
  if (event.private && !event.description) named.add("description");
  return FIELDS.filter((field) => named.has(field));
}

/** "Mon 16 Nov, 12:00 – 12:30", "Mon 16 Nov, 23:00 – Tue 17 Nov, 01:00", "Mon 16 Nov, all day" or a span of days. */
export function timeSpan(event: Pick<CardEvent, "start" | "end" | "all_day">, zone: string | null): string {
  if (event.all_day) {
    // An all-day event's start and end are midnights in the calendar's zone; its end is exclusive.
    const first = dayKey(event.start, zone);
    const last = addDays(dayKey(event.end, zone), -1);
    return last > first ? `${dateLabel(first)} – ${dateLabel(last)}` : dateLabel(first);
  }
  const first = dayKey(event.start, zone);
  const last = dayKey(event.end, zone);
  const from = `${dateLabel(first)}, ${clock(event.start, zone)}`;
  return last === first
    ? `${from} – ${clock(event.end, zone)}`
    : `${from} – ${dateLabel(last)}, ${clock(event.end, zone)}`;
}

/** The zone the times are in: the calendar's, else this browser's. */
export function zoneName(zone: string | null): string {
  return zone || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

export type Piece = { text: string } | { text: string; href: string };

const LINK = /https?:\/\/[^\s<>"']+/gi;
const TRAILING = new Set(").,;:!?]}");

/** How many closing punctuation marks end the link, which belong to the sentence around it. */
function trailing(raw: string): number {
  let end = raw.length;
  while (end > 0 && TRAILING.has(raw.charAt(end - 1))) end -= 1;
  return raw.length - end;
}

/** The notes as plain text pieces and https links; anything else (http, javascript:, markup) stays text. */
export function linkPieces(notes: string): Piece[] {
  const pieces: Piece[] = [];
  let at = 0;
  for (const match of notes.matchAll(LINK)) {
    const raw = match[0];
    const candidate = raw.slice(0, raw.length - trailing(raw));
    const href = conferenceLink(candidate);
    if (!href?.startsWith("https:")) continue;
    const start = match.index ?? 0;
    if (start > at) pieces.push({ text: notes.slice(at, start) });
    pieces.push({ text: candidate, href });
    at = start + candidate.length;
  }
  if (at < notes.length) pieces.push({ text: notes.slice(at) });
  return pieces;
}

/** Every ASCII punctuation mark Markdown could read as syntax, escaped so the notes stay the characters they are. */
const SYNTAX = /[\\`*_{}[\]()#+\-.!<>|~:&"'=$%^,;?@/]/g;

/** The notes as Markdown for the app's prose: plain text, line breaks kept, only the https links of `linkPieces`. */
export function notesMarkdown(notes: string): string {
  return notes
    .split(/\r?\n/)
    .map((line) =>
      linkPieces(line.trim())
        .map((piece) => ("href" in piece ? `<${piece.href}>` : piece.text.replace(SYNTAX, String.raw`\$&`)))
        .join(""),
    )
    .join("\\\n");
}
