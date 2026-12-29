// What a Heinzel senses, for its row in "Look inside" (ADR 0229, 0242). It hears one line with a message, all of it once
// a day and later only what is different; read from the oldest to the newest they say what it knows. Nothing is told
// here that it doesn't hear: a thing hz has no words for stands there under its own name.
import type { SchemaHeinzelHeard } from "@/api/schema";
import { spanWords } from "@/heinzel/life";
import { type MessageKey, t } from "@/i18n";
import { dayOf } from "@/lib/dayTime";
import { kilo } from "../room";
import { EACH_TIME, macApart, macWords } from "./mac";

type Value = unknown;
type Sheet = Record<string, Value>;
/** One thing it senses: what it is now, and what it last heard of it where that is something else. */
export type Sensed = { key: string; label: string; now: string; heard: string | null; asked: boolean };

const BEGINS = /^(?:\[([^\]]{1,40})\] )?What you sense: /;
/** The order in which a person asks about it. */
const ORDER = [
  "time",
  "outside",
  "runs_on",
  "lives_on",
  "mac_since",
  "load",
  "mac_heat",
  "power",
  "net",
  "mac_has",
  "your_person",
  "heinzels",
  "born",
  "made_by",
  "limit",
  "used_today",
];
/** It is told with the time of each message, and by the day it only knows when all is said anew. */
const LEFT_OUT = new Set(["day"]);
/** These it only reads when it looks itself up, for they are different at every question. */
const ASKED = new Set(["used_today", "mac_has"]);

const isSheet = (value: Value): value is Sheet => typeof value === "object" && value !== null && !Array.isArray(value);

/** What it heard last, from its lines with the newest first. */
export function lastHeard(heard: SchemaHeinzelHeard["heard"]): Sheet {
  const known: Sheet = {};
  for (const line of heard.toReversed().flatMap(({ lines }) => lines)) {
    const begins = BEGINS.exec(line);
    if (!begins) continue;
    try {
      const said: unknown = JSON.parse(line.slice(begins[0].length));
      if (isSheet(said)) Object.assign(known, said);
    } catch {
      // Not a sheet: it still stands among the lines word for word.
    }
  }
  return known;
}

const text = (value: Value): string => {
  if (Array.isArray(value)) return value.map(text).filter(Boolean).join(", ");
  if (isSheet(value))
    return Object.entries(value)
      .map(([name, one]) => `${name.replaceAll("_", " ")} ${text(one)}`)
      .join(", ");
  return value === null || value === undefined ? "" : String(value);
};
const joined = (...parts: Value[]): string => parts.map(text).filter(Boolean).join(", ");

/** How many other Heinzels are here. A line from before 28 December 2026 counted the Heinzel itself as well. */
function othersHere(rest: Sheet): number {
  const others = Number(rest.others_here ?? Number(rest.here_with_you) - 1);
  return Number.isFinite(others) ? Math.max(0, others) : 0;
}

/** hz tells it "your person"; on the page that is who reads it. */
const YOUR_PERSON = /^your person\b/;
/** "Monday, 2026-12-28, 11:29 (Europe/Berlin)" */
const CLOCK = /^(\p{L}+), \d{4}-\d{2}-\d{2}, (\d{2}:\d{2}).*$/u;
/** "2026-11-26, 08:12, 32 days ago" */
const BORN = /^(\d{4}-\d{2}-\d{2}), \d{2}:\d{2}, (.+)$/;

/** What is told of one thing, as one reads it. */
function words(key: string, value: Value): string {
  if (!isSheet(value)) {
    const said = text(value);
    if (key === "made_by") return said.replace(YOUR_PERSON, t("senses.you"));
    // The figures are for its AI, and stand among the lines word for word.
    if (key === "load") return said.split(" (")[0] ?? said;
    const born = key === "born" ? BORN.exec(said) : null;
    return born?.[1] ? joined(spanWords({ first: born[1], kind: "born" }, dayOf(new Date())), born[2]) : said;
  }
  const own = macWords(key, value);
  if (own !== null) return own;
  const { ...rest } = value;
  if (key === "outside") {
    const degrees = typeof rest.degrees === "number" ? `${rest.degrees} °C` : "";
    return joined(rest.part_of_the_day, rest.weather, degrees, rest.town);
  }
  if (key === "lives_on") return joined(rest.computer, rest.kind);
  if (key === "your_person") {
    const team = rest.team ? t("senses.team", { name: text(rest.team) }) : "";
    const from = rest.writes_from ? t("senses.from", { device: text(rest.writes_from) }) : "";
    const works = rest.works ? t("senses.works", { hours: text(rest.works) }) : "";
    return joined(rest.name, rest.role, team, works, from);
  }
  if (key === "heinzels") {
    const others = othersHere(rest);
    const elsewhere = isSheet(rest.elsewhere_as_last_heard) ? Object.entries(rest.elsewhere_as_last_heard) : [];
    return joined(
      t(others === 0 ? "senses.here.none" : others === 1 ? "senses.here.one" : "senses.here", { count: others }),
      ...elsewhere.map(([place, count]) => t("senses.elsewhere", { count: text(count), place })),
    );
  }
  if (key === "used_today") {
    const tokens = typeof rest.tokens === "number" ? t("room.tokens", { count: kilo(rest.tokens) }) : "";
    const minutes = t("senses.minutes", { count: text(rest.minutes_at_work) });
    return joined(tokens, rest.minutes_at_work === undefined ? "" : minutes);
  }
  return text(value);
}

const LABELS = new Set(ORDER);
const labelOf = (key: string): string =>
  LABELS.has(key)
    ? t(`senses.${key}` as MessageKey)
    : key.replaceAll("_", " ").replace(/^./, (one) => one.toUpperCase());
const rank = (key: string) => (LABELS.has(key) ? ORDER.indexOf(key) : ORDER.length);

/** Every thing it senses now or was told of, in the order of a person's questions. */
export function sensedRows(senses: Sheet, known: Sheet): Sensed[] {
  const now = macApart(senses);
  return [...new Set([...Object.keys(now), ...Object.keys(known)])]
    .filter((key) => !LEFT_OUT.has(key))
    .sort((a, b) => rank(a) - rank(b))
    .flatMap((key) => {
      const [is, was] = [words(key, now[key]), words(key, known[key])];
      if (!is && !was) return [];
      const other = !EACH_TIME.has(key) && !ASKED.has(key) && was !== "" && is !== was;
      return {
        key,
        label: labelOf(key),
        now: is || t("senses.gone"),
        heard: other ? was : null,
        asked: ASKED.has(key),
      };
    });
}

/** The most of it in a few words: the time, the weather, its Mac, and who writes to it. */
export function sensedShort(now: Sheet): string {
  const outside = isSheet(now.outside) ? { ...now.outside, part_of_the_day: undefined, town: undefined } : undefined;
  const lives = isSheet(now.lives_on) ? (now.lives_on.computer ?? now.lives_on.kind) : undefined;
  const person = isSheet(now.your_person) ? now.your_person.name : undefined;
  const time = text(now.time ?? null).replace(CLOCK, "$1, $2");
  return joined(time, outside && words("outside", outside), lives, person);
}
