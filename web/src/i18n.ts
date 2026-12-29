// Every string the app shows, in one catalogue (ADR 0039): adding a language is a file, not a refactor.
// The English messages live per area in ./messages/; this file assembles them and holds `t` and `format`.
import { stepsInGerman } from "./i18nGerman";
import { activity } from "./messages/activity";
import { add } from "./messages/add";
import { alerts } from "./messages/alerts";
import { answers } from "./messages/answers";
import { at } from "./messages/at";
import { calendar } from "./messages/calendar";
import { changes } from "./messages/changes";
import { chat } from "./messages/chat";
import { crew } from "./messages/crew";
import { diagram } from "./messages/diagram";
import { folders } from "./messages/folders";
import { goesBy } from "./messages/goesBy";
import { gone } from "./messages/gone";
import { heinzel } from "./messages/heinzel";
import { inside } from "./messages/inside";
import { insideCrew } from "./messages/insideCrew";
import { insideDone } from "./messages/insideDone";
import { jobPlaces } from "./messages/jobPlaces";
import { jobs } from "./messages/jobs";
import { letters } from "./messages/letters";
import { made } from "./messages/made";
import { night } from "./messages/night";
import { notes } from "./messages/notes";
import { notify } from "./messages/notify";
import { onboarding } from "./messages/onboarding";
import { outside } from "./messages/outside";
import { own } from "./messages/own";
import { places } from "./messages/places";
import { plugins } from "./messages/plugins";
import { point } from "./messages/point";
import { profile } from "./messages/profile";
import { reading } from "./messages/reading";
import { rule } from "./messages/rule";
import { runtime } from "./messages/runtime";
import { settings } from "./messages/settings";
import { shell } from "./messages/shell";
import { skills } from "./messages/skills";
import { type StepsKey, steps } from "./messages/steps";
import { takeover } from "./messages/takeover";
import { todo } from "./messages/todo";
import { topics } from "./messages/topics";
import { voice } from "./messages/voice";
import { workspaces } from "./messages/workspaces";

const en = {
  ...activity,
  ...add,
  ...answers,
  ...at,
  ...calendar,
  ...changes,
  ...chat,
  ...crew,
  ...diagram,
  ...todo,
  ...topics,
  ...insideCrew,
  ...notes,
  ...heinzel,
  ...jobPlaces,
  ...letters,
  ...folders,
  ...gone,
  ...goesBy,
  ...inside,
  ...insideDone,
  ...reading,
  ...jobs,
  ...made,
  ...night,
  ...notify,
  ...onboarding,
  ...outside,
  ...own,
  ...alerts,
  ...places,
  ...plugins,
  ...point,
  ...profile,
  ...rule,
  ...runtime,
  ...settings,
  ...shell,
  ...skills,
  ...takeover,
  ...voice,
  ...steps,
  ...workspaces,
} as const;

export type MessageKey = keyof typeof en;

type Values = Record<string, string | number>;
const filled = (text: string, values: Values): string =>
  text.replace(/\{(\w+)\}/g, (match, name: string) => (name in values ? shownVersion(String(values[name])) : match));

/** The message for `key`, with `{name}` placeholders filled from `values`. */
export function t(key: MessageKey, values: Values = {}): string {
  return filled(en[key], values);
}

export type Language = "English" | "German";
/** The same in the language of a talk; only what a Heinzel does for an answer has both (ADR 0252). */
export const tIn = (language: Language, key: StepsKey, values: Values = {}): string =>
  filled((language === "German" ? stepsInGerman : steps)[key], values);

/** A build's version as people read it: `0.9.100-dev.31`, not the file form `0.9.100.dev31`. Other text stays. */
export function shownVersion(text: string): string {
  return text.replace(/^(\d+\.\d+\.\d+(?:rc\d+)?)\.dev(\d+)$/, "$1-dev.$2");
}

const ordinals = new Intl.PluralRules("en", { type: "ordinal" });
const ORDINAL = { one: "ordinal.one", two: "ordinal.two", few: "ordinal.few", many: "ordinal.other" } as const;

/** A place in a row as people write it: 75th, 71st. */
export function ordinal(count: number): string {
  const rule = ordinals.select(count);
  return t(rule in ORDINAL ? ORDINAL[rule as keyof typeof ORDINAL] : "ordinal.other", { count });
}

const usd = new Intl.NumberFormat("en", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 4,
});
const dateTime = new Intl.DateTimeFormat("en", {
  dateStyle: "medium",
  timeStyle: "short",
  hourCycle: "h23",
});
const date = new Intl.DateTimeFormat("en", { dateStyle: "medium" });

export const format = {
  usd: (value: number) => usd.format(value),
  dateTime: (value: string) => dateTime.format(new Date(value)),
  date: (value: string) => date.format(new Date(value)),
};
