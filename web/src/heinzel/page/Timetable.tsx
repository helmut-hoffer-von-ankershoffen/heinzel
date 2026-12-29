// What a Heinzel does by itself: a row for each thing, with its time large at the left. The time is pressed to pick
// another one, the switch turns the row off until it is switched on again, and the row opens for everything else.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronDown, Clock, Play, Plus, Trash2, X, Zap } from "lucide-react";
import { type FormEvent, type RefObject, useEffect, useId, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { toTop } from "@/chat/inside/holdPlace";
import { useUnsaved } from "@/chat/inside/unsaved";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { StableInput } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { ExampleList } from "@/heinzel/ExampleList";
import { EMPTY_JOB, type Example, examplesFor } from "@/heinzel/examples";
import { useHeinzelChanges } from "@/heinzel/jobs/changes";
import { chosenWords } from "@/heinzel/jobs/JobAsk";
import { JobRuns, runLine, runMoment } from "@/heinzel/jobs/JobRuns";
import { beginWith, useChangeJob, useSaveJob, useTryJob } from "@/heinzel/jobs/queries";
import { Saved } from "@/heinzel/jobs/Saved";
import { StopRun } from "@/heinzel/jobs/StopRun";
import type { HeinzelJobs, JobView, JobWhen } from "@/heinzel/jobs/types";
import { UndoChange } from "@/heinzel/jobs/UndoChange";
import { useDraft } from "@/heinzel/jobs/useDraft";
import { butWords, daysOf, jobWhen, latestWords, momentWords } from "@/heinzel/jobs/when";
import { OwnRow } from "@/heinzel/own/OwnSchedule";
import { useOwnSchedule } from "@/heinzel/own/queries";
import { comings } from "@/heinzel/own/WhenItComes";
import { reasonOf } from "@/heinzel/press";
import { RunsOn } from "@/heinzel/rule/RunsOn";
import { ShowRule } from "@/heinzel/rule/ShowRule";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { WhoseClock } from "@/place/WhoseClock";
import { ConfirmDialog } from "./ConfirmDialog";
import { JobWords } from "./JobWords";

/** One time of the day: it stands on the button, and the line says only the days. */
const oneTime = ({ times, every_minutes: every }: JobWhen): string | null =>
  every === null && times.length === 1 ? (times[0] ?? null) : null;

/** The row in one glance: what comes next, and what it said last. */
function glance(
  { job, state, next_run: next, last_run: last, paused_until: again }: JobView,
  { zone }: HeinzelJobs,
  name: string,
  waits: string | null,
) {
  const said = last && last.outcome !== "running" ? last : null;
  const wrong = said?.outcome === "failed" || said?.outcome === "skipped";
  return {
    sound: job.with_sound && job.tell !== "never" ? t("page.self.withSound") : null,
    days: oneTime(job.when)
      ? `${daysOf(job.when)}${butWords(job.when.but)}${latestWords(job.when.not_after)}`
      : jobWhen(job),
    next:
      state === "paused"
        ? again
          ? t("page.self.offUntil", { when: momentWords(again, zone) })
          : t("page.self.off")
        : (waits ?? (next && t("page.self.next", { when: momentWords(next, zone) }))),
    last:
      said &&
      t(wrong ? "page.self.failed" : "page.self.last", { name, when: runMoment(said, zone), line: runLine(said) }),
    wrong,
  };
}

/** Pick another time, and it is saved with Done. */
function TimePick({
  sessionId,
  view,
  onClose,
}: {
  sessionId: string;
  view: JobView;
  /** With the time that was saved, or null when nothing was. */
  onClose: (saved: string | null) => void;
}) {
  const { job } = view;
  const id = useId();
  const stands = job.when.times[0] ?? "";
  /** Until somebody picks one it is the time that stands, which the chat may change while this is open. */
  const [picked, setPicked] = useState<string | null>(null);
  const time = picked ?? stands;
  useUnsaved(time !== stands);
  const seen = useRef<Pick<JobView, "job" | "saved">>(view);
  const input = useRef<HTMLInputElement>(null);
  const save = useSaveJob(sessionId);
  const pane = useRef<HTMLFormElement>(null);
  useEffect(() => input.current?.focus(), []);
  usePaneFocus({ open: true, pane, onClose: () => onClose(null), into: "none" });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (save.isPending || !time) return;
    if (time === stands) return onClose(null);
    seen.current = view; // the time of now, and all else about it, stood here when Done was pressed
    save.mutate({ words: { when: { ...job.when, times: [time] } }, seen }, { onSuccess: () => onClose(time) });
  };
  return (
    <form ref={pane} onSubmit={submit} className="flex flex-wrap items-center gap-2 px-3 pb-3">
      <label htmlFor={id}>{t("page.self.pick")}</label>
      <StableInput
        ref={input}
        id={id}
        type="time"
        value={time}
        required
        onValue={setPicked}
        className="min-h-11 w-32 rounded-lg border border-border bg-input px-3 text-base"
      />
      <Button type="submit" variant="solid" className="h-11" disabled={save.isPending}>
        <Check aria-hidden />
        {t("page.look.done")}
      </Button>
      {save.isError && (
        <p role="alert" className="w-full">
          {reasonOf(save.error)}
        </p>
      )}
    </form>
  );
}

/** A press on an example is a change like any other, by the person: it says so, and one press takes it back. */
function Begun({ sessionId, jobId, says }: { sessionId: string; jobId: string; says: string }) {
  const change = useHeinzelChanges(sessionId).data?.changes.find((one) => one.job_id === jobId && one.kind === "made");
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 pb-3">
      <p role="status">{says}</p>
      {change && <UndoChange sessionId={sessionId} change={change} />}
    </div>
  );
}

function Row({
  sessionId,
  name,
  jobs,
  view,
  retired,
  waits,
  opened,
  begun,
  heading,
}: {
  sessionId: string;
  name: string;
  jobs: HeinzelJobs;
  view: JobView;
  retired: boolean;
  waits: string | null;
  opened: boolean;
  /** A press on an example has just set it up. */
  begun: boolean;
  /** Where the keyboard goes when the row is gone. */
  heading: RefObject<HTMLElement | null>;
}) {
  const id = useId();
  const { job } = view;
  const [open, setOpen] = useState(opened);
  useEffect(() => {
    if (opened) setOpen(true);
  }, [opened]);
  const [removing, setRemoving] = useState(false);
  const back = useRef<HTMLElement>(null);
  const change = useChangeJob(sessionId);
  const attempt = useTryJob(sessionId);
  const [picking, setPicking] = useState(false);
  /** The time that was saved here: once it is another one, it is nothing to call saved. */
  const [picked, setPicked] = useState<string | null>(null);
  const clock = useRef<HTMLButtonElement>(null);
  const { days, next, sound, last, wrong } = glance(view, jobs, name, waits);
  const runsOn = chosenWords(job.runs_on);
  const working = view.last_run?.outcome === "running" || attempt.isPending;
  const failure = attempt.error ?? change.error;
  const time = oneTime(job.when);
  const off = view.state === "paused";
  /** It is switched on, and something else keeps it from working: nowhere does it say "On" then. */
  const held = waits !== null && !off;
  return (
    <li data-comes={job.job_id} className="text-sm @lg:text-base">
      <div className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] items-center gap-x-3 p-3">
        {retired ? (
          <span className="text-base font-semibold tabular-nums">{time}</span>
        ) : (
          <Button
            ref={clock}
            type="button"
            aria-label={t(job.when.rule ? "rule.open" : time ? "page.self.time" : "page.self.times", {
              time: time ?? "",
              title: job.title,
            })}
            title={t(job.when.rule ? "rule.trigger" : "page.self.time.title")}
            aria-expanded={time ? picking : undefined}
            className="h-11 px-0 text-base font-semibold tabular-nums"
            onClick={() => {
              setPicked(null);
              if (time) setPicking(!picking);
              else setOpen(true);
            }}
          >
            {time ?? (job.when.rule ? <Zap aria-hidden /> : <Clock aria-hidden />)}
          </Button>
        )}
        <Button
          type="button"
          variant="ghost"
          aria-expanded={open}
          aria-controls={`${id}-open`}
          onClick={() => setOpen(!open)}
          className="h-auto min-h-11 min-w-0 justify-start px-1 py-0.5 text-left text-base font-medium whitespace-normal"
        >
          <span id={`${id}-title`} className="min-w-0 [overflow-wrap:anywhere]">
            {job.title}
          </span>
          <ChevronDown aria-hidden className={cn("size-4 text-muted-foreground", open && "rotate-180")} />
        </Button>
        {!retired && (
          <span className={cn("flex flex-col items-center gap-0.5", held && "grayscale")}>
            <Switch
              labelledBy={`${id}-title`}
              on={view.state === "on"}
              disabled={change.isPending}
              onToggle={() => {
                attempt.reset();
                change.mutate({ job_id: job.job_id, change: view.state === "paused" ? "resume" : "pause" });
              }}
            />
            <span aria-hidden className="text-xs">
              {t(off ? "page.self.switch.off" : held ? "page.self.switch.waits" : "page.self.switch.on")}
            </span>
          </span>
        )}
        <div className="col-start-2 col-end-4 flex flex-col gap-0.5 px-1">
          <p className={cn("text-foreground/80 [overflow-wrap:anywhere]", job.when.rule && !open && "line-clamp-4")}>
            {working
              ? t("page.self.working")
              : retired
                ? days
                : [...(off || held ? [next, days] : [days, next]), sound].filter(Boolean).join(" · ")}
          </p>
          {runsOn && !open && <p>{t("page.self.runsOn", { model: runsOn })}</p>}
          {last && !open && <p className={cn("line-clamp-3 [overflow-wrap:anywhere]", wrong && "text-warn")}>{last}</p>}
        </div>
      </div>
      {begun && (
        <Begun
          sessionId={sessionId}
          jobId={job.job_id}
          says={t(held ? "page.self.begun.waits" : "page.self.begun", { name })}
        />
      )}
      {picking && (
        <TimePick
          sessionId={sessionId}
          view={view}
          onClose={(saved) => {
            flushSync(() => {
              setPicking(false);
              setPicked(saved);
            });
            clock.current?.focus();
          }}
        />
      )}
      {picked !== null && picked === time && (
        <p role="status" className="px-3 pb-3">
          <Saved />
        </p>
      )}
      {failure && (
        <p role="alert" className="px-3 pb-3">
          {reasonOf(failure)}
        </p>
      )}
      <div id={`${id}-open`} hidden={!open} className="flex min-w-0 flex-col gap-4 p-3">
        {open && (
          <>
            <hr className="-mx-3 -mt-3 border-border" />
            {retired ? (
              <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{job.task}</p>
            ) : (
              <Editor sessionId={sessionId} name={name} view={view} zone={jobs.zone} />
            )}
            <section aria-label={t("page.self.said", { name })} className="flex flex-col gap-2">
              <h4 className="text-xs font-medium text-muted-foreground">{t("page.self.said", { name })}</h4>
              <JobRuns sessionId={sessionId} jobId={job.job_id} zone={jobs.zone} working={working} />
            </section>
            {!retired && (
              <div data-row-actions="" className="flex flex-wrap gap-2">
                <StopRun sessionId={sessionId} jobs={jobs} view={view} />
                {view.state === "on" && (
                  <Button
                    type="button"
                    className="min-h-11"
                    disabled={working}
                    onClick={() => {
                      change.reset();
                      attempt.mutate(job.job_id);
                    }}
                  >
                    <Play aria-hidden />
                    {t(working ? "page.self.working" : "page.self.try")}
                  </Button>
                )}
                <Button
                  type="button"
                  className="min-h-11 text-bad"
                  disabled={change.isPending}
                  onClick={(event) => {
                    back.current = event.currentTarget;
                    setRemoving(true);
                  }}
                >
                  <Trash2 aria-hidden />
                  {t("jobs.remove")}
                </Button>
              </div>
            )}
          </>
        )}
      </div>
      {removing && (
        <ConfirmDialog
          title={t("jobs.removeTitle", { title: job.title })}
          confirm={t("jobs.remove")}
          cancel={t("jobs.removeKeep")}
          opener={back}
          busy={change.isPending}
          destructive
          onCancel={() => setRemoving(false)}
          onConfirm={() =>
            change.mutate(
              { job_id: job.job_id, change: "remove" },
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
          <p>{t("jobs.removeMeans")}</p>
        </ConfirmDialog>
      )}
    </li>
  );
}

/** It saves itself, and says so in one quiet word. */
function Editor({ sessionId, name, view, zone }: { sessionId: string; name: string; view: JobView; zone: string }) {
  const { job, change, leave, again, missing, state, error } = useDraft(sessionId, view);
  const { rule, aside } = job.when;
  return (
    <div className="flex flex-col gap-1">
      <JobWords
        sessionId={sessionId}
        job={job}
        name={name}
        missing={missing}
        runs={
          <>
            <RunsOn
              sessionId={sessionId}
              taskId={job.job_id}
              title={job.title}
              now={rule ? "trigger" : "schedule"}
              other={!!(rule ? aside?.schedule : aside?.rule)}
            />
            {rule && <ShowRule sessionId={sessionId} taskId={job.job_id} title={job.title} zone={zone} />}
          </>
        }
        onChange={change}
        onLeave={leave}
      />
      <p role="status" className="min-h-5">
        {!missing && state === "saving" && t("jobs.save.saving")}
        {!missing && state === "saved" && <Saved />}
      </p>
      {state === "failed" && (
        <div data-row-actions="" className="flex flex-wrap items-center gap-3">
          <p role="alert">{t("jobs.save.failed", { reason: reasonOf(error) })}</p>
          <Button type="button" className="min-h-11" onClick={again}>
            {t("jobs.save.again")}
          </Button>
        </div>
      )}
    </div>
  );
}

/** Half a sentence does nothing by itself yet, so a new one waits for a press; from then on it saves itself. */
function NewRow({
  sessionId,
  name,
  before,
  onClose,
}: {
  sessionId: string;
  name: string;
  before: HeinzelJobs;
  onClose: (made: string | null) => void;
}) {
  const [job, setJob] = useState(EMPTY_JOB);
  useUnsaved(job !== EMPTY_JOB);
  const [missing, setMissing] = useState(false);
  const save = useSaveJob(sessionId);
  const form = useRef<HTMLFormElement>(null);
  const field = () => form.current?.querySelector("textarea");
  // biome-ignore lint/correctness/useExhaustiveDependencies: only when it opens
  useEffect(() => field()?.focus(), []);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (save.isPending) return;
    if (!job.task.trim()) {
      setMissing(true);
      field()?.focus();
      return;
    }
    const known = new Set(before.jobs.map((view) => view.job.job_id));
    save.mutate(
      { words: job },
      { onSuccess: ({ jobs }) => onClose(jobs.find((view) => !known.has(view.job.job_id))?.job.job_id ?? null) },
    );
  };
  return (
    <form
      ref={form}
      onSubmit={submit}
      aria-label={t("page.self.new")}
      className="flex flex-col gap-3 rounded-xl border border-border bg-card p-3 text-sm"
    >
      <JobWords
        sessionId={sessionId}
        job={job}
        name={name}
        missing={missing}
        runs={<RunsOn sessionId={sessionId} taskId={null} title="" now="schedule" other={false} />}
        onChange={(change) => {
          setMissing(false);
          setJob({ ...job, ...change });
        }}
      />
      {save.isError && <p role="alert">{reasonOf(save.error)}</p>}
      <PaneActions align="end" words="all" className="mt-0">
        <PaneAction icon={X} onClick={() => onClose(null)}>
          {t("jobs.cancel")}
        </PaneAction>
        <PaneAction icon={Check} primary type="submit" disabled={save.isPending}>
          {t("page.self.start")}
        </PaneAction>
      </PaneActions>
    </form>
  );
}

/** Three things to press while it does nothing by itself. */
function ToBegin({
  sessionId,
  jobs,
  labelledBy,
  onBegun,
}: {
  sessionId: string;
  jobs: HeinzelJobs;
  labelledBy: string;
  onBegun: (id: string) => void;
}) {
  const client = useQueryClient();
  const begin = useMutation({
    mutationFn: (example: Example) => beginWith(client, sessionId, example),
    onSuccess: onBegun,
  });
  return (
    <>
      <ExampleList
        examples={examplesFor(jobs)}
        labelledBy={labelledBy}
        busy={begin.isPending}
        onPick={(one) => begin.mutate(one)}
      />
      {begin.isError && (
        <p role="alert" className="text-sm">
          {t("messageBox.notBegun")}
        </p>
      )}
    </>
  );
}

/**
 * With nothing yet but what every Heinzel does (ADR 0223), three examples are the way to begin; one can also say it in
 * the chat, or fill it in here.
 */
export function Timetable({
  sessionId,
  name,
  jobs,
  retired = false,
  waits = null,
  begun,
  wanted = null,
  onExample,
}: {
  sessionId: string;
  name: string;
  jobs: HeinzelJobs;
  retired?: boolean;
  /** The job, or the entry of its own schedule, that a link leads to. */
  wanted?: string | null;
  /** An example was pressed and set up: the id of its job. */
  onExample?: (id: string) => void;
  /** Why nothing here is done at its time now, in words: nobody is signed in, or the day's limit is reached. */
  waits?: string | null;
  /** The id of what a press on an example has just set up. */
  begun?: unknown;
}) {
  const title = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const [writing, setWriting] = useState(false);
  const [made, setMade] = useState<string | null>(null);
  const list = useRef<HTMLUListElement>(null);
  const own = useOwnSchedule(sessionId);
  // A retired one wakes no more. Who asked for a reminder can't know which of the two it became: it is one list.
  const entries = retired ? [] : (own.data?.entries ?? []);
  const rows = comings(jobs.jobs, entries, jobs.zone);
  const none = rows.length === 0;
  const unasked = jobs.jobs.length === 0 && entries.every(({ standing }) => standing);
  const missing = !retired && own.isError && !own.data;
  const fresh = jobs.jobs.some(({ job }) => job.job_id === begun);
  // The example that was pressed is gone, and after Undo so is its row: the keyboard goes on here.
  const stood = useRef(fresh);
  useEffect(() => {
    if (stood.current !== fresh) heading.current?.focus();
    stood.current = fresh;
  }, [fresh]);
  const there = wanted !== null && rows.some(({ id }) => id === wanted);
  useEffect(() => {
    if (!there) return;
    const row = [...(list.current?.children ?? [])].find((one) => one.getAttribute("data-comes") === wanted);
    if (row instanceof HTMLElement) toTop(row);
  }, [there, wanted]);
  if (none && retired) return null;
  return (
    <section aria-labelledby={title} className="flex flex-col gap-3">
      <h2 id={title} ref={heading} tabIndex={-1} className="text-base font-semibold outline-none">
        {t(retired ? "page.self.did" : "page.self", { name })}
      </h2>
      {unasked && !writing && !missing && !own.isPending && (
        <div className="flex flex-col items-start gap-2">
          <p id={`${title}-nothing`} className="text-sm text-foreground/80 @lg:text-base">
            {t(none ? "page.self.nothing" : "page.self.nothingAsked", { name })}
          </p>
          {onExample && (
            <ToBegin sessionId={sessionId} jobs={jobs} labelledBy={`${title}-nothing`} onBegun={onExample} />
          )}
        </div>
      )}
      {!none && <WhoseClock />}
      {!none && (
        <ul ref={list} className="flex flex-col divide-y divide-border rounded-xl border border-border bg-card">
          {rows.map(({ kind, id }) => {
            const entry = kind === "own" && entries.find((one) => one.entry_id === id);
            if (entry)
              return (
                <OwnRow
                  key={`own ${id}`}
                  sessionId={sessionId}
                  entry={entry}
                  zone={jobs.zone}
                  waits={waits}
                  opened={id === wanted}
                  heading={heading}
                />
              );
            const view = kind === "job" && jobs.jobs.find(({ job }) => job.job_id === id);
            return (
              view && (
                <Row
                  key={`job ${id}`}
                  sessionId={sessionId}
                  name={name}
                  jobs={jobs}
                  view={view}
                  retired={retired}
                  waits={waits}
                  opened={id === made || id === wanted}
                  begun={id === begun}
                  heading={heading}
                />
              )
            );
          })}
        </ul>
      )}
      {missing && <p className="text-sm">{t("own.coming.failed")}</p>}
      {writing && (
        <NewRow
          sessionId={sessionId}
          name={name}
          before={jobs}
          onClose={(id) => {
            setMade(id);
            setWriting(false);
            heading.current?.focus();
          }}
        />
      )}
      {!retired && !writing && (
        <Button type="button" className="min-h-11 self-start" onClick={() => setWriting(true)}>
          <Plus aria-hidden />
          {t("page.self.add")}
        </Button>
      )}
    </section>
  );
}
