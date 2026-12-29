// "When it comes": all that brings a Heinzel by itself in one list, its jobs and its own schedule together. A person who
// asked to be reminded does not know which of the two it became. The soonest first; what hz has every Heinzel do at
// night last and quiet. That there is nothing is said only once both were read and hold nothing.
import { AlarmClock, CalendarClock, type LucideIcon, Moon, Zap } from "lucide-react";
import { NotYet, Row } from "@/chat/inside/Block";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import type { JobView } from "@/heinzel/jobs/types";
import { jobWhen, momentWords } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { lineWords } from "@/heinzel/rule/words";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { stands } from "./OwnSchedule";
import { type OwnTime, useOwnSchedule } from "./queries";

/** One thing that brings it: `id` is the job's, or the entry's of its own schedule. */
export type Coming = {
  kind: "job" | "own";
  id: string;
  title: string;
  note: string | null;
  next: string | null;
  /** It runs on a trigger, not at times. */
  trigger: boolean;
  /** Every Heinzel does it, nobody asked for it. */
  standing: boolean;
};

function jobSays(view: JobView, zone: string): string {
  if (view.last_run?.outcome === "running") return t("inside.jobs.works");
  if (view.state === "paused")
    return view.paused_until
      ? t("inside.jobs.pausedUntil", { when: momentWords(view.paused_until, zone) })
      : t("inside.jobs.paused");
  if (view.job.when.rule) return jobWhen(view.job);
  return view.next_run ? t("inside.jobs.next", { when: momentWords(view.next_run, zone) }) : t("inside.jobs.rests");
}

/** The moment itself, for the times may be written in different zones. What has none comes after all that have one. */
const moment = ({ next }: Coming): number => (next ? Date.parse(next) : Number.MAX_SAFE_INTEGER);

/** Jobs and entries as one list, in the order a person looks for them. */
export function comings(jobs: readonly JobView[], entries: readonly OwnTime[], zone: string | undefined): Coming[] {
  const all: Coming[] = [
    ...jobs.map((view) => ({
      kind: "job" as const,
      id: view.job.job_id,
      title: seen(view.job.title),
      note: jobSays(view, zone ?? "UTC"),
      next: view.state === "paused" ? null : view.next_run,
      trigger: !!view.job.when.rule,
      standing: false,
    })),
    ...entries.map((entry) => ({
      kind: "own" as const,
      id: entry.entry_id,
      title: lineWords(entry),
      note: stands(entry, zone),
      next: entry.next_at,
      trigger: !!entry.rule,
      standing: entry.standing,
    })),
  ];
  return all.sort((one, other) => Number(one.standing) - Number(other.standing) || moment(one) - moment(other));
}

const iconOf = ({ kind, standing, trigger }: Coming): LucideIcon =>
  standing ? Moon : trigger ? Zap : kind === "own" ? AlarmClock : CalendarClock;

export function WhenItComes({ sessionId, onOpen }: Readonly<{ sessionId: string; onOpen: (row: Coming) => void }>) {
  const jobs = useHeinzelJobs(sessionId);
  const own = useOwnSchedule(sessionId);
  // Half of the list would say that a reminder is not set: what is missing is said beside what is there.
  const missing = [jobs, own].filter(({ data }) => !data);
  const read = {
    isPending: missing.some(({ isPending }) => isPending),
    isError: missing.some(({ isError }) => isError),
    isFetching: missing.some(({ isFetching }) => isFetching),
    refetch: () => Promise.all(missing.map(({ refetch }) => refetch())), // one press asks for all that is missing
  };
  const rows = comings(jobs.data?.jobs ?? [], own.data?.entries ?? [], jobs.data?.zone);
  return (
    <>
      {rows.length > 0 && (
        <ul className="flex flex-col">
          {rows.map((row) => (
            <li
              key={`${row.kind} ${row.id}`}
              className={cn("flex flex-col", row.standing && "text-xs text-muted-foreground")}
            >
              <Row icon={iconOf(row)} title={row.title} note={row.note} onClick={() => onOpen(row)} />
            </li>
          ))}
        </ul>
      )}
      {missing.length > 0 ? (
        <NotYet read={read} failed={t("own.coming.failed")} />
      ) : (
        rows.length === 0 && <p className="text-sm text-muted-foreground">{t("inside.jobs.none")}</p>
      )}
    </>
  );
}
