// How full a Heinzel's room is and with what: tokens as its AI counts them, and pages, which a person knows.

import type { SchemaHeinzelModulesHeinzelContextModelsChatContext } from "@/api/schema";
import { plainText } from "@/chat/answer/plainText";
import { t } from "@/i18n";
import { displayName } from "@/layout/settingsSections";

/** The answer of `chat-context`. */
export type Room = SchemaHeinzelModulesHeinzelContextModelsChatContext;
export type RoomPart = Room["parts"][number];
export type RoomKind = RoomPart["kind"];
/** One thing in it, such as an answer, a file or a connector. */
export type RoomItem = RoomPart["items"][number];
export type RoomWhat = RoomItem["what"];
export type RoomCan = NonNullable<RoomItem["can"]>;

/** A printed page holds about this many tokens of plain text. */
const PAGE = 700;

/** Two digits are enough of a guess: 12, 130, 1,400. */
function rounded(count: number): number {
  const step = 10 ** Math.max(0, Math.floor(Math.log10(count)) - 1);
  return Math.round(count / step) * step;
}

/** "about 12 pages", "half a page", "a few lines". */
export function pages(tokens: number): string {
  const count = tokens / PAGE;
  if (count < 0.3) return t("room.pages.lines");
  if (count < 0.75) return t("room.pages.half");
  const whole = Math.round(count);
  return whole === 1 ? t("room.pages.one") : t("room.pages.many", { count: rounded(whole).toLocaleString("en") });
}

/** Tokens as they are read at a glance: 640, 9.4K, 200K, 1.2M. */
export function kilo(tokens: number): string {
  if (tokens < 1000) return String(Math.round(tokens));
  const [size, unit] = tokens < 999_950 ? [tokens / 1000, "K"] : [tokens / 1_000_000, "M"];
  return `${size.toFixed(1).replace(/\.0$/, "")}${unit}`;
}

export const percentOf = (tokens: number, limit: number | null): number => (limit ? (tokens / limit) * 100 : 0);

/** "15 %", and "<1 %" for what is there but small; a dash where nobody says how much there is. */
export function share(tokens: number, limit: number | null): string {
  if (!limit) return "–";
  const percent = percentOf(tokens, limit);
  return percent > 0 && percent < 1 ? "<1 %" : `${Math.round(percent)} %`;
}

/** While an answer grows its AI's own count is newer than the parts: what they don't account for is that answer's. */
export function withGrowing(room: Room): Room {
  const known = room.parts.reduce(
    (sum, { kind, tokens }) => (kind === "free" || kind === "reserve" ? sum : sum + tokens),
    0,
  );
  const more = room.used - known;
  if (more <= 0) return known > room.used ? { ...room, used: known } : room;
  const work = room.parts.find(({ kind }) => kind === "work");
  const rest = room.parts.filter((part) => part !== work);
  return {
    ...room,
    parts: [...rest, { kind: "work", items: work?.items ?? [], more: 0, tokens: (work?.tokens ?? 0) + more }],
  };
}

/** The AI's own count and hz's reckoning may differ by so much of the count and still be the same number. */
const SAME = 0.1;

/**
 * One number everywhere. Where the AI's last count still holds, it is that one, exact, and the parts are its split. Where
 * it doesn't (what its tools brought has left since, or an answer grows) it is what hz works out from it.
 */
export function oneNumber(read: Room): Room & { exact: boolean } {
  const room = withGrowing(read);
  const { counted, limit, used } = room;
  if (!counted || !used || room.answering || Math.abs(counted - used) > SAME * counted)
    return { ...room, exact: false };
  const kept = room.parts.find(({ kind }) => kind === "reserve")?.tokens ?? 0;
  const exactly = (tokens: number) => Math.round((tokens * counted) / used);
  const parts = room.parts.map((part) => {
    if (part.kind === "reserve") return part;
    if (part.kind === "free") return { ...part, tokens: Math.max(0, (limit ?? 0) - counted - kept) };
    const items = part.items.map((item) => ({ ...item, tokens: exactly(item.tokens) }));
    return { ...part, tokens: exactly(part.tokens), items };
  });
  return { ...room, used: counted, parts, exact: true };
}

/**
 * What all that is only fetched when needed would take; a plus where hz doesn't know the size of some of it, and nothing
 * where it knows none.
 */
export function waitingSize({ waiting, waiting_more: more }: Pick<Room, "waiting" | "waiting_more">): string {
  const sizes = waiting.flatMap(({ waits }) => waits ?? []);
  if (sizes.length === 0) return "";
  const all = kilo(sizes.reduce((sum, size) => sum + size, 0));
  return sizes.length < waiting.length || more > 0 ? `${all}+` : all;
}

/** What makes room, as far as there is something to do. */
export function moreRoom({ parts, can_sum_up }: Pick<Room, "parts" | "can_sum_up">) {
  const has = (kind: RoomKind) => parts.some((part) => part.kind === kind && part.tokens > 0);
  if (has("files") && has("connectors")) return "room.how.both" as const;
  if (has("files")) return "room.how.files" as const;
  if (has("connectors")) return "room.how.connectors" as const;
  return can_sum_up ? ("room.how.talk" as const) : null;
}

/** From here on it says what happens next. */
export const NEARLY_FULL = 80;

/** What a person feels: how much of the room for the talk is taken, before its older part is summed up. */
export type TalkRoom = Pick<Room, "talk" | "talk_room">;
export const talkPercent = ({ talk, talk_room }: TalkRoom): number => Math.min(100, percentOf(talk, talk_room));

/**
 * Its AI's whole room is nearly taken. A long talk never does that, for hz sums it up by itself: files and connectors
 * do, and those only the person can take away. The one state with a colour.
 */
export const needsYou = ({ used, limit }: Pick<Room, "used" | "limit">): boolean =>
  percentOf(used, limit) >= NEARLY_FULL;

/** The one number about the room, in words: "Room for about 26 more questions". */
export type RoomSays = Pick<Room, "questions_left" | "used" | "limit">;
export function roomWords(name: string, room: RoomSays): string {
  const { questions_left: left } = room;
  if (needsYou(room)) return t("room.left.little");
  if (left === null) return t("room.left.some");
  if (left < 1) return t("room.left.none", { name });
  return t(left === 1 ? "room.left.one" : "room.left.many", { count: left });
}

/** An answer that is being written, in about as many tokens as hz counts once it is there. */
const LETTERS = 3.6;
export const tokensOf = (text: string): number => Math.round(text.length / LETTERS);

/** How many questions still fit once the talk has grown by so much, at the size its questions had so far. */
export function leftAfter({ questions_left: left, talk, talk_room: room }: Room, grown: number): number | null {
  if (left === null || talk >= room) return left;
  return Math.max(0, Math.round((left * (room - talk - grown)) / (room - talk)));
}

/** What the next question costs at this moment: less while the AI still has the talk at hand. */
export function nextCost({ next_usd, next_usd_cold, cached_until }: Room, now = Date.now()): number | null {
  const warm = cached_until !== null && Date.parse(cached_until) > now;
  return warm ? next_usd : (next_usd_cold ?? next_usd);
}

/** A thing by its name; a message by its first words where it is in sight, for hz sends none of the talk along. */
export function itemName({ what, id, name }: RoomItem, heinzel: string, text: (id: string) => string): string {
  const words = id && (what === "yours" || what === "its" || what === "run") ? text(id) : "";
  if (words) return t(what === "yours" ? "room.what.yoursSays" : "room.what.itsSays", { name: heinzel, words });
  if (what === "around" && id && text(id)) return t("room.what.aroundBeside", { words: text(id) });
  if (what === "plugin" && name) return displayName(name);
  return name || t(`room.what.${what}`, { name: heinzel });
}

const LINK = /!?\[([^\]]+)\]\(\S+?\)/g;
const FIRST_WORDS = 90;
/** So much of a message that one knows which it is. */
export function firstWords(text: string): string {
  const plain = plainText(text.replace(LINK, "$1"));
  const words = plain.replace(/\s+/g, " ").trim();
  return words.length > FIRST_WORDS ? `${words.slice(0, FIRST_WORDS).trimEnd()}…` : words;
}

/** hz keeps so many added lines, each so long. */
export const ADDED = 10;
export const ADDED_LETTERS = 300;

export const summaryLines = (text: string): string[] =>
  text
    .split("\n")
    .map((line) => line.replace(/^\s*[-–•]\s*/, "").trim())
    .filter(Boolean);
