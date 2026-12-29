// A job's times in words. Clock times are the workspace's own, so nothing here converts them; only the next run is a
// moment, said in the workspace's zone too, so that "Every day at 00:25" and "today at 00:25" are the same time.
import { ruleWords } from "@/heinzel/rule/words";
import { ordinal, t } from "@/i18n";
import { addDays, dayKey } from "@/layout/agendaModel";
import { knownZone, zoneTime } from "@/lib/zoneTime";
import { type HeinzelJob, type HeinzelJobs, type JobWhen, WEEKDAYS, type Weekday } from "./types";

const list = new Intl.ListFormat("en-GB", { type: "conjunction" });
/** "a, b and c". */
export const together = (items: readonly string[]): string => list.format(items);

/** "07:00" before "19:00": times of the day are written with two digits each. */
const byClock = (one: string, other: string): number => one.localeCompare(other);

const DAY = 24 * 60;

const isSet = (days: readonly Weekday[], wanted: readonly Weekday[]) =>
  days.length === wanted.length && wanted.every((day) => days.includes(day));

export const WORKDAYS: Weekday[] = WEEKDAYS.slice(0, 5);
export const everyDay = (days: readonly Weekday[]): boolean => days.length === 0 || days.length === 7;
export const onWorkdays = (days: readonly Weekday[]): boolean => isSet(days, WORKDAYS);

/** "Every day", "Weekdays", "Mondays and Thursdays". */
export function dayWords(days: readonly Weekday[]): string {
  if (everyDay(days)) return t("jobs.when.everyDay");
  if (onWorkdays(days)) return t("jobs.when.weekdays");
  if (isSet(days, WEEKDAYS.slice(5))) return t("jobs.when.weekends");
  return together(WEEKDAYS.filter((day) => days.includes(day)).map((day) => t(`jobs.days.${day}`)));
}

const WHICH = ["first", "second", "third", "fourth", "last"] as const;

/** "the 1st", "the last day", "the last Friday", "the first workday": one day of a month, as `MonthDay` in hz has it. */
export function monthDayWords(day: string): string {
  if (day === "last") return t("jobs.month.lastDay");
  if (/^\d+$/.test(day)) return t("jobs.month.number", { day: ordinal(Number(day)) });
  const [said, what] = day.split(" ");
  const which = WHICH.find((one) => one === said);
  const weekday = WEEKDAYS.find((one) => one === what);
  if (!which || !(weekday || what === "workday")) return day;
  return t("jobs.month.which", {
    which: t(`jobs.month.${which}`),
    day: weekday ? t(`jobs.month.${weekday}`) : t("jobs.month.workday"),
  });
}

/** "On the 1st and the 15th of each month", or the weekdays. */
export function daysOf({ days, of_month: month }: Pick<JobWhen, "days" | "of_month">): string {
  if (!month?.length) return dayWords(days);
  const short = month.some((day) => Number(day) > 28); // such a month has its last day for it
  return t(short ? "jobs.month.onShort" : "jobs.month.on", { days: together(month.map(monthDayWords)) });
}

/** ", if missed not after 09:00": the latest start; empty without one. */
export const latestWords = (latest: JobWhen["not_after"]): string =>
  latest ? t("jobs.when.notAfter", { time: latest }) : "";

/** The first and the last of full hours in a row, "8:00" and "22:00"; null for any other times. */
function hourly(times: readonly string[]): { from: string; to: string } | null {
  if (times.length < 3 || times.some((time) => !time.endsWith(":00"))) return null;
  const hours = times.map((time) => Number(time.slice(0, 2)));
  if (hours.some((hour, index) => index > 0 && hour !== (hours[index - 1] ?? 0) + 1)) return null;
  return { from: `${hours[0]}:00`, to: `${hours.at(-1)}:00` };
}

/** "Every 2 hours", as a choice and as the beginning of a line. */
export const often = (every: number): string =>
  every === 60
    ? t("jobs.when.everyHour")
    : every % 60 === 0
      ? t("jobs.when.everyHours", { count: every / 60 })
      : t("jobs.when.everyMinutes", { count: every });

const dayInUtc = (key: string) => new Date(`${key}T12:00:00Z`);

/** ", but tomorrow at 20:00 and not on 4 January": the single days to come that are different; empty without one. */
export function butWords(but: JobWhen["but"], now: Date = new Date()): string {
  const today = dayKey(now, null);
  const days = (but ?? []).filter(({ day }) => day >= today).sort((one, other) => one.day.localeCompare(other.day));
  if (days.length === 0) return "";
  const said = days.map(({ day, at }) => {
    const words =
      day === today
        ? t("jobs.but.today")
        : day === addDays(today, 1)
          ? t("jobs.but.tomorrow")
          : t("jobs.but.on", { date: date.format(dayInUtc(day)) });
    return at.length === 0
      ? t("jobs.but.not", { day: words })
      : t("jobs.but.at", { day: words, times: together([...at].sort(byClock)) });
  });
  return t("jobs.but.days", { days: together(said) });
}

/** The times with the single days that are different: "Every day at 18:00, but tomorrow at 20:00". */
export const whenWords = (when: JobWhen, now: Date = new Date()): string =>
  `${usualWords(when)}${butWords(when.but, now)}${latestWords(when.not_after)}`;

/** "Every day at 00:25 and 07:25", "Every hour, on the hour, day and night", "Every 2 hours from 08:00 to 22:00". */
export function usualWords({ times, days, every_minutes: every, first, last, of_month }: JobWhen): string {
  if (every !== null) {
    if (first && last) {
      const words = t("jobs.when.between", { often: often(every), from: first, to: last });
      return everyDay(days) ? words : `${dayWords(days)}, ${inSentence(words)}`;
    }
    if (every === DAY) return t("jobs.when.at", { days: t("jobs.when.everyDay"), times: "00:00" });
    return t(every % 60 === 0 ? "jobs.when.onTheHour" : "jobs.when.dayAndNight", { often: often(every) });
  }
  if (times.length === 0) return t("jobs.when.asked");
  const sorted = [...times].sort(byClock);
  const row = hourly(sorted);
  const on = daysOf({ days, of_month });
  if (row && everyDay(days) && !of_month?.length) return t("jobs.when.hourly", row);
  if (row) return t("jobs.when.hourlyOn", { ...row, days: on });
  return t("jobs.when.at", { days: on, times: together(sorted) });
}

/** When a job runs, whichever of the two it is: its times, or its trigger in the sentence hz wrote for it. */
export const jobWhen = ({ title, task, when }: Pick<HeinzelJob, "title" | "task" | "when">): string =>
  when.rule ? ruleWords(when.rule, `${title} ${task}`) : whenWords(when);

/** "every day at 07:00": the same words inside a sentence; a weekday keeps its capital. */
export const inSentence = (words: string): string =>
  words.replace(/^(Every|Weekdays|Weekends|Only|On a trigger|On|When|Each|Wenn|Jedes)\b/, (word) => word.toLowerCase());

/** "Every hour, on the hour, day and night" says enough of an only job; a time of the day comes with the job's name. */
export function timeWords(job: HeinzelJob, only: boolean): string {
  const { title, when } = job;
  const oftenADay = when.every_minutes !== null || hourly([...when.times].sort(byClock)) !== null;
  return only && oftenADay ? whenWords(when) : t("jobs.new.jobAt", { title, when: inSentence(jobWhen(job)) });
}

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
  return t("jobs.moment.on", { day: (near ? longDay : date).format(dayInUtc(key)), time });
}

/** What stands on the card after the press: only what hz knows about the first run and the next one. */
export function createdWords(
  name: string,
  { jobs: [view], service, zone, problem }: Pick<HeinzelJobs, "jobs" | "service" | "zone" | "problem">,
  now: Date = new Date(),
): string {
  if (problem) return t("jobs.new.createdWaits", { problem });
  if (!view) return t("jobs.new.createdAsked", { name });
  const { next_run, last_run: last } = view;
  const when = next_run && service ? momentWords(next_run, zone, now).replace(/^today /, "") : null;
  if (last?.outcome === "failed" || last?.outcome === "skipped") {
    const start = t("jobs.new.createdFailed", { reason: last.reason });
    return `${start} ${when ? t("jobs.new.next", { when }) : t("jobs.new.alone")}`;
  }
  const kind = view.job.today ? "today" : view.job.tell === "every-time" ? "notice" : "report";
  const done = last?.outcome === "done" || last?.outcome === "partly";
  const first = t(done ? `jobs.new.first.${kind}Done` : `jobs.new.first.${kind}`, { name });
  return when
    ? t("jobs.new.created", { first, when })
    : `${t("jobs.new.justCreated")} ${first}. ${t("jobs.new.alone")}`;
}
