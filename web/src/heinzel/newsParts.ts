// Which answers of hz show which part of a Heinzel. The parts are those hz tells with a change (`_news_parts.py`).
import type { QueryKey } from "@tanstack/react-query";
import { keys } from "@/api/keys";

export type NewsPart =
  | "self"
  | "jobs"
  | "asks"
  | "changes"
  | "own"
  | "talk"
  | "level"
  | "folders"
  | "data"
  | "places"
  | "alerts"
  | "topics"
  | "notes"
  | "skills"
  | "todo"
  | "mind"
  | "made"
  | "chat"
  | "crew"
  | "calendar"
  /** What its AI used stands in hz's record now. */
  | "cost"
  /** A setting of hz was written, in Settings, in a terminal or by a module. */
  | "settings"
  /** Not from hz: it has another name or state, and an answer about others names it. */
  | "names"
  /** Nor this: it has another look, which an answer about others draws. Most figures are drawn from the news. */
  | "looks";

/** Each answer once, with what it shows. Name, look, mood and state come with the news and need no read. */
const SHOWS: readonly (readonly [QueryKey, ...NewsPart[]])[] = [
  [keys.heinzel.session(""), "chat"],
  [keys.heinzel.chatTimesOf(""), "chat"],
  [keys.heinzel.hands(""), "chat"],
  [keys.heinzel.calendarSuggestions, "chat", "names"],
  [keys.heinzel.jobs(""), "jobs", "asks", "changes", "names", "looks"],
  [keys.heinzel.jobRuns.all(""), "jobs"],
  // Its jobs go by the AI of the talk where they have none of their own.
  [keys.heinzel.jobModels(""), "jobs", "talk", "level"],
  [keys.heinzel.taskRules.all(""), "jobs"],
  [keys.heinzel.jobPlaces, "jobs"],
  [keys.heinzel.changes(""), "changes", "names", "looks"],
  [keys.heinzel.ownSchedule(""), "own"],
  [keys.heinzel.coming(0), "jobs", "own", "names"],
  // What it has cost may have used up a limit, and then it answers no more.
  [keys.heinzel.level(""), "level", "cost"],
  [keys.heinzel.chatModel(""), "talk", "level"],
  [keys.heinzel.inside.all(""), "talk"],
  [keys.heinzel.room.all(""), "talk", "level"],
  // What it suggested stays as it was said; whether it still fits is seen from the Heinzel as it is now.
  [keys.heinzel.profileProposal(""), "chat"],
  [keys.heinzel.webSearches.all(""), "chat"],
  [keys.heinzel.givenFolders(""), "folders"],
  [keys.heinzel.things.all(""), "folders"],
  [keys.heinzel.dataRights.all(""), "data"],
  [keys.heinzel.toolPlaces.all, "places"],
  [keys.heinzel.chatToolsAll, "places"],
  [keys.heinzel.alertRights(""), "alerts"],
  [keys.heinzel.alerts, "alerts", "names"],
  [keys.heinzel.topics.all, "topics", "crew", "names", "looks"],
  [keys.heinzel.notes.all, "notes", "names"],
  [keys.heinzel.noteFiles, "notes"],
  [keys.heinzel.person("text"), "notes"],
  [keys.heinzel.skills.all, "skills"],
  [keys.heinzel.todo(""), "todo"],
  [keys.heinzel.mind(""), "mind"],
  [keys.heinzel.goesBy(""), "mind", "folders"],
  [keys.heinzel.life(""), "mind"],
  [keys.heinzel.nights(""), "mind"],
  [keys.heinzel.artifacts, "made", "names"],
  [keys.heinzel.done.all(""), "made"],
  [keys.heinzel.crewNet(null, null, ""), "crew", "topics", "names"],
  [keys.heinzel.crewTalk("", null, 0), "crew", "names"],
  [keys.heinzel.crewMessages("", 0, ""), "crew", "names"],
  [keys.heinzel.outsideAgents, "crew"],
  [keys.ai.usage(""), "cost"],
  [keys.system.config.show, "settings"],
];

/** Another Heinzel that an answer kept under one Heinzel tells of: its cards, what came of them, what it did with others. */
type Tells = { session_id?: string } | null | undefined;

/** Whom an answer of one Heinzel tells of besides: what is told about those makes it old, too. */
export function othersIn(data: unknown): string[] {
  if (typeof data !== "object" || data === null) return [];
  const { asks, done, elsewhere, offered } = data as Record<string, unknown>;
  const list = (all: unknown): Tells[] => (Array.isArray(all) ? all : []);
  const cards = list(asks).map((ask) => (ask as { other?: Tells } | null)?.other);
  return [...cards, ...list(done), ...list(elsewhere), ...list(offered)].flatMap((one) => one?.session_id ?? []);
}

const kindOf = (key: QueryKey) => String(key[1]);

/** These parts are told with a new look or name, too, when nothing else changed. */
const WITH_A_LOOK: ReadonlySet<string> = new Set<NewsPart>(["self", "changes", "level"]);
export const isOnlyLook = (parts: readonly string[]): boolean => parts.every((part) => WITH_A_LOOK.has(part));

const JOBS = kindOf(keys.heinzel.jobs(""));
const isEmpty = (all: unknown): boolean => Array.isArray(all) && all.length === 0;
/** Whether this answer shows how a Heinzel looks: its jobs draw one only on a card, or on what came of a card. */
export function drawsLooks(kind: string, data: unknown): boolean {
  if (kind !== JOBS || typeof data !== "object" || data === null) return true;
  const { asks, done } = data as Record<string, unknown>;
  return !(isEmpty(asks) && isEmpty(done));
}
export const LIST = kindOf(keys.heinzel.sessions);

/** All that can be old: the list too, when nobody can say what was missed. */
export const EVERY_KIND: ReadonlySet<string> = new Set([LIST, ...SHOWS.map(([key]) => kindOf(key))]);

const ABOUT = new Map<string, Set<string>>();
for (const [key, ...parts] of SHOWS)
  for (const part of parts) ABOUT.set(part, (ABOUT.get(part) ?? new Set()).add(kindOf(key)));
const AREAS = new Map(SHOWS.map(([key]) => [kindOf(key), String(key[0])]));
/** Whether the news say when this answer is old. */
export const isTold = ([area, kind]: QueryKey): boolean =>
  typeof kind === "string" && EVERY_KIND.has(kind) && (AREAS.get(kind) ?? "heinzel") === area;

/** They say nothing that has to be read: the row itself came with the news, and the calendar asks its own place. */
const NOTHING = new Set<string>();
for (const part of ["self", "calendar"]) ABOUT.set(part, NOTHING);

/** The kinds of answers that show this part; all of them for one that a newer hz tells and this page doesn't know. */
export const kindsAbout = (part: string): ReadonlySet<string> => ABOUT.get(part) ?? EVERY_KIND;
