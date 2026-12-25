// The one question about a job and its one press (ADR 0194): who asks, what, when, all it may do without asking again,
// and "Yes, do this" or "No", none of them chosen. The same card stands in the chat, on the Heinzel's page, on Today
// and at the end of the form. The words are hz's own; the reason and the task are marked as the Heinzel's or yours.
import { type ReactNode, useEffect, useId, useState } from "react";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { t } from "@/i18n";
import { lasting, MayList } from "./MayList";
import { addsFreedom } from "./may";
import type { HeinzelAsk, HeinzelJob } from "./types";
import { whenWords } from "./when";

/** How long the buttons rest after the text under them was replaced, so that no press meets words nobody has read. */
export const REREAD_MS = 1_500;

function heading(ask: HeinzelAsk, name: string): string {
  if (ask.heinzel) return t("jobs.ask.heinzel", { name, other: ask.heinzel.name });
  if (ask.move) return t("jobs.ask.move", { name, workspace: ask.move.workspace });
  const title = ask.job?.title ?? "";
  if (!ask.approved) return t(ask.by === "person" ? "jobs.ask.newByYou" : "jobs.ask.new", { name, title });
  if (ask.by === "person") return t("jobs.ask.changeByYou", { title });
  return t(ask.job && addsFreedom(ask.job, ask.approved) ? "jobs.ask.more" : "jobs.ask.change", { name, title });
}

function Part({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  return (
    // biome-ignore lint/a11y/useSemanticElements: a fieldset would announce a form where there is only text
    <div role="group" aria-labelledby={id} className="flex min-w-0 flex-col gap-1">
      <h4 id={id} className="text-xs font-medium text-muted-foreground">
        {label}
      </h4>
      {children}
    </div>
  );
}

const Before = ({ text }: { text: string }) => (
  <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{t("jobs.ask.before", { before: text })}</p>
);

const written = "whitespace-pre-wrap [overflow-wrap:anywhere]";

/** Everything a yes to this job agrees to; what differs from the approved job says what it was. */
export function JobText({
  job,
  approved,
  home,
  together,
  times = true,
}: {
  job: HeinzelJob;
  approved: HeinzelJob | null;
  home?: string;
  /** How many minutes all commands of a run have together; said only where their own limits add up to more. */
  together?: number;
  /** False where the times stand right above already: the job's own row. A question always says them. */
  times?: boolean;
}) {
  const changed = <T,>(read: (one: HeinzelJob) => T): T | null =>
    approved && read(approved) !== read(job) ? read(approved) : null;
  const when = changed((one) => whenWords(one.when));
  const task = changed((one) => one.task);
  const tell = changed((one) => t(`jobs.tell.${one.tell}`));
  const title = changed((one) => one.title);
  const minutes = changed((one) => one.minutes);
  const commands = job.may.flatMap((may) => (may.kind === "commands" ? may.commands : []));
  const longest = commands.reduce((sum, command) => sum + command.timeout_seconds, 0);
  return (
    <>
      {title && <Before text={title} />}
      {times && (
        <Part label={t("jobs.ask.when")}>
          <p>{whenWords(job.when)}</p>
          {when && <Before text={when} />}
        </Part>
      )}
      <Part label={t("jobs.ask.task")}>
        <p className={written}>{job.task}</p>
      </Part>
      {task && (
        <Part label={t("jobs.ask.beforeTask")}>
          <p className={`${written} text-muted-foreground`}>{task}</p>
        </Part>
      )}
      <Part label={t("jobs.ask.may")}>
        <MayList job={job} approved={approved} home={home} />
        {together && longest > together * 60 && (
          <p className="pt-1 text-xs text-muted-foreground">
            {t("jobs.ask.together", { time: lasting(together * 60) })}
          </p>
        )}
        <p className="pt-1 text-xs text-muted-foreground">{t("jobs.ask.elseAsks")}</p>
        {commands.length > 0 && <p className="text-xs text-muted-foreground">{t("jobs.ask.folderChanges")}</p>}
      </Part>
      <Part label={t("jobs.ask.tell")}>
        <p>{t(`jobs.tell.${job.tell}`)}</p>
        {tell && <Before text={tell} />}
        <p className="text-xs text-muted-foreground">{t("jobs.ask.report", { time: lasting(job.minutes * 60) })}</p>
        {minutes && <Before text={lasting(minutes * 60)} />}
      </Part>
    </>
  );
}

export function JobAsk({
  ask,
  name,
  look,
  home,
  together,
  busy,
  problem,
  changed = false,
  pays = null,
  onAnswer,
}: {
  ask: HeinzelAsk;
  name: string;
  look: HeinzelLook;
  home?: string;
  together?: number;
  busy: boolean;
  /** Why the last press did not count, in hz's words. */
  problem?: string | null;
  /** The text is another one than the person has pressed on. */
  changed?: boolean;
  /** Who pays for it, in words; null when hz can't tell. */
  pays?: string | null;
  onAnswer: (yes: boolean, digest: string) => void;
}) {
  const title = useId();
  const note = useId();
  // The text the buttons stand for. Another one under the same card is said, and the buttons wait until it can be read.
  const [text, setText] = useState({ digest: ask.digest, changed, resting: changed });
  if (text.digest !== ask.digest) setText({ digest: ask.digest, changed: true, resting: true });
  useEffect(() => {
    if (!text.resting) return;
    const timer = setTimeout(() => setText((now) => ({ ...now, resting: false })), REREAD_MS);
    return () => clearTimeout(timer);
  }, [text]);
  const { job, heinzel, move, takes_over: old } = ask;
  return (
    <section
      aria-labelledby={title}
      aria-describedby={text.changed ? note : undefined}
      className="flex min-w-0 flex-col gap-3 rounded-lg border border-warn bg-card p-3 text-sm"
    >
      <div className="flex items-start gap-3">
        <HeinzelAvatar view="bust" {...look} className="size-10 shrink-0 overflow-hidden" />
        <h3 id={title} className="min-w-0 flex-1 self-center font-semibold [overflow-wrap:anywhere]">
          {heading(ask, name)}
        </h3>
      </div>
      {text.changed && (
        <p id={note} role="status" className="text-warn">
          {t("jobs.ask.changed")}
        </p>
      )}
      {ask.why && (
        <figure className="flex flex-col gap-1">
          <figcaption className="text-xs font-medium text-muted-foreground">
            {ask.by === "heinzel" ? t("jobs.ask.itsReason", { name }) : t("jobs.ask.givenReason")}
          </figcaption>
          <blockquote className={`border-l-2 border-border pl-3 ${written}`}>{ask.why}</blockquote>
        </figure>
      )}
      {job && <JobText job={job} approved={ask.approved} home={home} together={together} />}
      {move && <p>{t("jobs.ask.moveMeans")}</p>}
      {heinzel && (
        <>
          <Part label={t("jobs.ask.role", { name: heinzel.name })}>
            <div className="flex items-start gap-3">
              {heinzel.appearance && (
                <HeinzelAvatar
                  view="bust"
                  {...appearanceLook(heinzel.appearance)}
                  className="size-10 shrink-0 overflow-hidden"
                />
              )}
              <p className={written}>{heinzel.role}</p>
            </div>
          </Part>
          {heinzel.jobs.length > 0 && (
            <Part label={t("jobs.ask.itsJobs")}>
              <ul className="flex flex-col gap-3">
                {heinzel.jobs.map((one) => (
                  <li key={one.job_id} className="flex flex-col gap-3 rounded-lg border border-border p-3">
                    <p className="font-semibold [overflow-wrap:anywhere]">{one.title}</p>
                    <JobText job={one} approved={null} home={home} together={together} />
                  </li>
                ))}
              </ul>
            </Part>
          )}
        </>
      )}
      {old && (
        <Part label={t("jobs.ask.until")}>
          <p className="[overflow-wrap:anywhere]">
            {t(old.beside ? "jobs.ask.untilBeside" : "jobs.ask.untilSwitch", { what: old.what, where: old.where })}
          </p>
        </Part>
      )}
      {(job || heinzel) && pays && (
        <Part label={t("jobs.pays")}>
          <p className="[overflow-wrap:anywhere]">{pays}</p>
        </Part>
      )}
      {problem && <p role="alert">{problem}</p>}
      {/* Whoever has just pressed looks here, at the end of a long card, and does not see the note at its top. */}
      {text.changed && <p className="text-warn">{t("jobs.ask.changedAbove")}</p>}
      <div className="flex flex-wrap gap-2">
        {([true, false] as const).map((yes) => (
          <Button
            key={String(yes)}
            type="button"
            data-pane-action
            disabled={busy || text.resting}
            onClick={() => onAnswer(yes, text.digest)}
          >
            {t(yes ? "jobs.ask.yes" : "jobs.ask.no")}
          </Button>
        ))}
      </div>
    </section>
  );
}
