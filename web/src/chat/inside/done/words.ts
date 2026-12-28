// How the tab "Done" says when, how long and what for.
import type { SchemaDoneFile, SchemaDoneFor } from "@/api/schema";
import { t } from "@/i18n";
import { dayHeading, timeOfDay } from "@/lib/dayTime";
import { howLong } from "../money";

/** "Today, 14:05". */
export const when = (at: string): string => t("done.at", { day: dayHeading(at), time: timeOfDay(at) });

/** "under a second", "12 seconds". */
export const lasted = (seconds: number): string =>
  seconds < 0.95 ? t("done.moment") : howLong(Math.max(1, Math.round(seconds)));

/** What it was done for: the question, the job, or hz itself. */
export function forWhat(why: SchemaDoneFor): string {
  if (why.by === "job") return t("done.for.job", { job: why.job ?? "" });
  if (why.by === "hz") return t("done.for.hz");
  return why.asked ? t("done.for.person", { asked: why.asked }) : t("done.for.noWords");
}

/** "today, 14:05", in the middle of a line. */
function amid(at: string): string {
  const day = dayHeading(at);
  const small = [t("oneChat.today"), t("oneChat.yesterday")].includes(day) ? day.toLowerCase() : day;
  return t("done.at", { day: small, time: timeOfDay(at) });
}

/** Whether the list holds more than one change of this file. */
export const often = ({ earlier: e }: SchemaDoneFile): boolean => !!e && e.made + e.changed + e.removed > 0;

/** What became of a file, in one line: "Changed twice · last today, 15:52", "Deleted · Today, 15:01 · changed twice before". */
export function became(file: SchemaDoneFile): string {
  const before = file.earlier?.changed ?? 0;
  if (file.what === "changed" && before > 0)
    return facts(
      before === 1 ? t("done.files.changed2") : t("done.files.changedN", { count: before + 1 }),
      t("done.files.last", { when: amid(file.at) }),
    );
  return facts(
    t(file.what === "made" && often(file) ? "done.files.madeAgain" : `done.files.${file.what}`),
    when(file.at),
    file.what === "removed" &&
      before > 0 &&
      t(before === 1 ? "done.files.before1" : before === 2 ? "done.files.before2" : "done.files.beforeN", {
        count: before,
      }),
  );
}

/** Short facts in one line; what is empty leaves no gap. */
export const facts = (...all: (string | false | null | undefined)[]): string => all.filter(Boolean).join(" · ");
