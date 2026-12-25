// What the card of a new Heinzel says, read from hz's question: when it works, how it tells the person and what it may
// use; and after the press only what hz knows about the first run and the next one.
import { t } from "@/i18n";
import type { DataKind, HeinzelAsk, HeinzelJob, HeinzelJobs } from "./types";
import { inSentence, momentWords, whenWords } from "./when";

export type Access = { kind: "read"; data: DataKind } | { kind: "folder"; folder: string };
export type NewHeinzel = Omit<NonNullable<HeinzelAsk["heinzel"]>, "jobs"> & { jobs: HeinzelJob[] };

/** All it may use, each thing once: access belongs to the Heinzel, whichever of its jobs needs it. */
export function accessOf({ jobs }: NewHeinzel): Access[] {
  const all = jobs
    .flatMap(({ may }) => may)
    .map((may): Access => (may.kind === "read" ? may : { kind: "folder", folder: may.folder }));
  return [...new Map(all.map((one) => [one.kind === "read" ? one.data : one.folder, one])).values()];
}

/** "Every hour, on the hour" says enough of an only job; a time of the day comes with the job's name. */
export const timeWords = ({ title, when }: HeinzelJob, only: boolean): string =>
  only && when.every_minutes !== null
    ? whenWords(when)
    : t("jobs.new.jobAt", { title, when: inSentence(whenWords(when)) });

export function createdWords(
  { jobs: [view], service, zone }: Pick<HeinzelJobs, "jobs" | "service" | "zone">,
  now: Date = new Date(),
): string {
  if (!view) return t("jobs.new.createdAsked");
  const { next_run, last_run: last } = view;
  const when = next_run && service ? momentWords(next_run, zone, now).replace(/^today /, "") : null;
  if (last?.outcome === "failed" || last?.outcome === "skipped") {
    const start = t("jobs.new.createdFailed", { reason: last.reason });
    return `${start} ${when ? t("jobs.new.next", { when }) : t("jobs.new.alone")}`;
  }
  const kind = view.job.tell === "every-time" ? "notice" : "report";
  const first = t(last?.outcome === "done" ? `jobs.new.first.${kind}Done` : `jobs.new.first.${kind}`);
  return when
    ? t("jobs.new.created", { first, when })
    : `${t("jobs.new.justCreated")} ${first}. ${t("jobs.new.alone")}`;
}
