// Every string the app shows, in one catalogue (ADR 0039): adding a language is a file, not a refactor.
// The English messages live per area in ./messages/; this file assembles them and holds `t` and `format`.
import { activity } from "./messages/activity";
import { calendar } from "./messages/calendar";
import { changes } from "./messages/changes";
import { chat } from "./messages/chat";
import { heinzel } from "./messages/heinzel";
import { jobs } from "./messages/jobs";
import { notify } from "./messages/notify";
import { onboarding } from "./messages/onboarding";
import { plugins } from "./messages/plugins";
import { point } from "./messages/point";
import { runtime } from "./messages/runtime";
import { settings } from "./messages/settings";
import { shell } from "./messages/shell";

const en = {
  ...activity,
  ...calendar,
  ...changes,
  ...chat,
  ...heinzel,
  ...jobs,
  ...notify,
  ...onboarding,
  ...plugins,
  ...point,
  ...runtime,
  ...settings,
  ...shell,
} as const;

export type MessageKey = keyof typeof en;

/** The message for `key`, with `{name}` placeholders filled from `values`. */
export function t(key: MessageKey, values: Record<string, string | number> = {}): string {
  return en[key].replace(/\{(\w+)\}/g, (match, name: string) =>
    name in values ? shownVersion(String(values[name])) : match,
  );
}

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
