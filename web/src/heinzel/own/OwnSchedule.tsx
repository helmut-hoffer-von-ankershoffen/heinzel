// When a Heinzel wakes itself (ADR 0206): one row for each entry, in hz's own words, among its jobs. It opens to the
// words the Heinzel wakes with, and to what its person can do: pause it, remove it and let its notification make a
// sound. What hz set for every Heinzel can only be paused.
import { AlarmClock, ChevronDown, Moon, Pause, Play, RotateCw, Trash2, Zap } from "lucide-react";
import { type RefObject, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { runLine } from "@/heinzel/jobs/JobRuns";
import { AfterReading } from "@/heinzel/jobs/QuestionCard";
import { momentWords } from "@/heinzel/jobs/when";
import { lines, seen } from "@/heinzel/jobs/words";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { useRunEntry } from "@/heinzel/rule/queries";
import { RunsOn } from "@/heinzel/rule/RunsOn";
import { ShowRule } from "@/heinzel/rule/ShowRule";
import { entryName, lineWords } from "@/heinzel/rule/words";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { type OwnTime, useChangeOwn } from "./queries";

const SUMMARY =
  "grid min-h-14 cursor-pointer list-none grid-cols-[4.5rem_minmax(0,1fr)_auto] items-center gap-x-3 p-3 [&::-webkit-details-marker]:hidden";

/** What the line does not say: when it comes next, or what keeps it. */
export function stands({ state, next_at, by_person }: OwnTime, zone: string | undefined): string | null {
  if (state === "waits") return t("own.waits");
  if (by_person) return t("own.byYou");
  return next_at ? t("own.next", { when: momentWords(next_at, zone) }) : null;
}

/** One entry as a row of what a Heinzel does by itself (`page/Timetable.tsx`). */
export function OwnRow({
  sessionId,
  entry,
  zone,
  waits,
  opened = false,
  heading,
}: {
  sessionId: string;
  entry: OwnTime;
  zone: string | undefined;
  /** Why nothing comes at its time now. */
  waits: string | null;
  /** A link led to it. */
  opened?: boolean;
  /** Where the keyboard goes on once the entry is gone. */
  heading: RefObject<HTMLElement | null>;
}) {
  const change = useChangeOwn(sessionId);
  const run = useRunEntry(sessionId);
  const [removing, setRemoving] = useState(false);
  const back = useRef<HTMLElement>(null);
  const sound = useId();
  const line = lineWords(entry);
  const paused = entry.state === "paused";
  const more = (!paused && waits) || stands(entry, zone);
  const Icon = entry.standing ? Moon : entry.rule ? Zap : AlarmClock;
  return (
    <li
      data-comes={entry.entry_id}
      className={cn("text-sm @lg:text-base", entry.standing && "text-foreground/80 @lg:text-sm")}
    >
      <details open={opened} className="group">
        <summary className={SUMMARY}>
          <Icon aria-hidden className="size-5 justify-self-center" />
          <span className="flex min-w-0 flex-col [overflow-wrap:anywhere]">
            <span
              className={cn(!entry.standing && "font-medium", entry.rule && "line-clamp-4 group-open:line-clamp-none")}
            >
              {line}
            </span>
            {more && <span className="text-foreground/80">{more}</span>}
            {entry.runs_on && <span>{t("page.self.runsOn", { model: entry.runs_on.words })}</span>}
            {entry.runs_on?.instead && <span className="text-warn">{entry.runs_on.instead}</span>}
          </span>
          <ChevronDown aria-hidden className="size-4 text-muted-foreground group-open:rotate-180" />
        </summary>
        <div className="flex min-w-0 flex-col gap-3 px-3 pb-4">
          {entry.standing && <p>{t("own.standing")}</p>}
          {entry.after_reading && <AfterReading />}
          {entry.runs_on?.instead && entry.runs_on.chosen && (
            <p>{t("page.self.runsOn.chosen", { model: entry.runs_on.chosen })}</p>
          )}
          {entry.runs_on?.why && <p>{t("page.self.runsOn.why", { why: seen(entry.runs_on.why) })}</p>}
          {entry.prompt && (
            <figure className="flex flex-col gap-0.5">
              <figcaption className="text-xs font-medium text-muted-foreground">{t("own.prompt")}</figcaption>
              <blockquote className="border-l-2 border-border pl-3 whitespace-pre-wrap [overflow-wrap:anywhere]">
                {lines(entry.prompt)}
              </blockquote>
            </figure>
          )}
          {!entry.standing && entry.state !== "missed" && (
            <RunsOn
              sessionId={sessionId}
              taskId={entry.entry_id}
              title={entryName(entry)}
              now={entry.rule ? "trigger" : "schedule"}
              other={entry.can_switch}
            />
          )}
          {entry.rule && (
            <ShowRule sessionId={sessionId} taskId={entry.entry_id} title={entryName(entry)} zone={zone} />
          )}
          {typeof entry.with_sound === "boolean" && (
            <div className="flex min-h-11 items-center gap-3">
              <Switch
                labelledBy={sound}
                on={entry.with_sound}
                disabled={change.isPending}
                onToggle={() =>
                  change.mutate({ entry_id: entry.entry_id, change: entry.with_sound ? "silent" : "sound" })
                }
              />
              <span id={sound}>{t("own.sound")}</span>
            </div>
          )}
          <div data-row-actions="" className="flex flex-wrap items-center gap-2">
            {entry.rule && !paused && (
              <Button
                type="button"
                data-pane-action
                disabled={run.isPending}
                aria-label={t("rule.runNowOf", { line })}
                onClick={() => run.mutate(entry.entry_id)}
              >
                <Play aria-hidden />
                {t(run.isPending ? "page.self.working" : "page.self.try")}
              </Button>
            )}
            {entry.state !== "missed" && (
              <Button
                type="button"
                data-pane-action
                disabled={change.isPending}
                aria-label={t(paused ? "own.resumeLabel" : "own.pauseLabel", { line })}
                onClick={() => change.mutate({ entry_id: entry.entry_id, change: paused ? "resume" : "pause" })}
              >
                {paused ? <RotateCw aria-hidden /> : <Pause aria-hidden />}
                {t(paused ? "jobs.resume" : "jobs.pause")}
              </Button>
            )}
            {!entry.standing && (
              <Button
                type="button"
                data-pane-action
                disabled={change.isPending}
                aria-label={t("own.removeLabel", { line })}
                onClick={(event) => {
                  back.current = event.currentTarget;
                  setRemoving(true);
                }}
              >
                <Trash2 aria-hidden />
                {t("jobs.remove")}
              </Button>
            )}
          </div>
          {run.data && !run.isPending && <p role="status">{runLine(run.data)}</p>}
          {run.isError && <p role="alert">{reasonOf(run.error)}</p>}
          {change.isError && <p role="alert">{reasonOf(change.error)}</p>}
        </div>
      </details>
      {removing && (
        <ConfirmDialog
          title={t("own.removeTitle")}
          confirm={t("jobs.remove")}
          cancel={t("own.keep")}
          opener={back}
          busy={change.isPending}
          destructive
          onCancel={() => setRemoving(false)}
          onConfirm={() =>
            change.mutate(
              { entry_id: entry.entry_id, change: "remove" },
              {
                onSuccess: () => {
                  back.current = heading.current;
                  setRemoving(false);
                },
                onError: () => setRemoving(false),
              },
            )
          }
        >
          <p className="[overflow-wrap:anywhere]">{line}</p>
        </ConfirmDialog>
      )}
    </li>
  );
}
