// How a place in time is said: short beside a finger, whole for whoever listens.
import type { SchemaChatSection } from "@/api/schema";
import { t } from "@/i18n";
import { addDays } from "@/layout/agendaModel";
import { dayHeading, dayOf, timeOfDay } from "@/lib/dayTime";

const short = (zone: string, year: boolean) =>
  new Intl.DateTimeFormat("en-GB", {
    ...{ weekday: "short", day: "numeric", month: "short", timeZone: zone },
    ...(year ? { year: "numeric" } : {}),
  });

/** "Today", "Yesterday", "Tue, 16 Dec", with the year when it is another one. */
export function dayShort(at: string, now: Date, zone: string): string {
  const [day, today] = [dayOf(at, zone), dayOf(now, zone)];
  if (day === today) return t("oneChat.today");
  if (day === addDays(today, -1)) return t("oneChat.yesterday");
  return short(zone, day.slice(0, 4) !== today.slice(0, 4)).format(new Date(at));
}

/** What a section is called: its heading, the jobs that spoke, or the first words in it. */
export function nameOf(section: SchemaChatSection): string {
  if (section.title) return section.title;
  if (section.kind === "runs") {
    const [first = "", ...more] = section.jobs ?? [];
    const names = more.length ? t("chatTime.jobs", { first, count: more.length }) : first;
    return section.runs > 1 ? t("chatTime.runs", { names, count: section.runs }) : names;
  }
  return section.first || t("chatTime.noWords");
}

/** The whole place in one sentence, for a screen reader. */
export const placeWords = (section: SchemaChatSection, now: Date, zone: string): string =>
  `${dayHeading(section.at, now, zone)}, ${timeOfDay(section.at, zone)}, ${nameOf(section)}`;
