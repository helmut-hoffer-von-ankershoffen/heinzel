// A job's times in words. Clock times are the workspace's own, so nothing here converts them; only the next run is a
// moment, said in the workspace's zone too, so that "Every day at 00:25" and "today at 00:25" are the same time.
import { t } from "@/i18n";
import { addDays, dayKey } from "@/layout/agendaModel";
import { knownZone, zoneTime } from "@/lib/zoneTime";
import { type JobWhen, WEEKDAYS, type Weekday } from "./types";

const list = new Intl.ListFormat("en-GB", { type: "conjunction" });
/** "a, b and c". */
export const together = (items: readonly string[]): string => list.format(items);

const isSet = (days: readonly Weekday[], wanted: readonly Weekday[]) =>
  days.length === wanted.length && wanted.every((day) => days.includes(day));

function dayWords(days: readonly Weekday[]): string {
  if (days.length === 0 || days.length === 7) return t("jobs.when.everyDay");
  if (isSet(days, WEEKDAYS.slice(0, 5))) return t("jobs.when.weekdays");
  if (isSet(days, WEEKDAYS.slice(5))) return t("jobs.when.weekends");
  return together(WEEKDAYS.filter((day) => days.includes(day)).map((day) => t(`jobs.days.${day}`)));
}

/** "Every day at 00:25 and 07:25", "Mondays at 08:00", "Every hour, on the hour", "Only when you ask". */
export function whenWords(when: JobWhen): string {
  const { times, days, every_minutes: every } = when;
  if (every !== null) {
    if (every === 60) return t("jobs.when.everyHour");
    return every % 60 === 0
      ? t("jobs.when.everyHours", { count: every / 60 })
      : t("jobs.when.everyMinutes", { count: every });
  }
  if (times.length === 0) return t("jobs.when.asked");
  return t("jobs.when.at", { days: dayWords(days), times: together([...times].sort()) });
}

/** "every day at 07:00": the same words inside a sentence; a weekday keeps its capital. */
export const inSentence = (words: string): string =>
  words.replace(/^(Every|Weekdays|Weekends|Only)/, (word) => word.toLowerCase());

const longDay = new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" });
const date = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", timeZone: "UTC" });

/** "today at 00:25", "tomorrow at 07:25", "on Monday at 08:00", "on 4 January at 08:00", in `zone`. */
export function momentWords(iso: string, zone: string | undefined, now: Date = new Date()): string {
  const own = knownZone(zone) ? (zone ?? null) : null;
  const key = dayKey(iso, own);
  const today = dayKey(now, own);
  const time = zoneTime(new Date(iso), own ?? undefined);
  if (key === today) return t("jobs.moment.today", { time });
  if (key === addDays(today, 1)) return t("jobs.moment.tomorrow", { time });
  if (key === addDays(today, -1)) return t("jobs.moment.yesterday", { time });
  const near = key > addDays(today, -7) && key < addDays(today, 7);
  const noon = new Date(`${key}T12:00:00Z`);
  return t("jobs.moment.on", { day: (near ? longDay : date).format(noon), time });
}
