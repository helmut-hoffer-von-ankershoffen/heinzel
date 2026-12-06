// The Doctor page's "Process activity" section (ADR 0184): the verdict first, a window switch, one stacked share bar
// of where the CPU time goes, who asked, and the process facts. One card per reporting hz process.
import { useState } from "react";
import { ACTIVITY_WINDOWS, type ActivityWindowSeconds, useActivity } from "@/api/activity";
import { headName, megabytes, type Process, percent, sharesOf, uptime, windowOf } from "@/components/activityView";
import { CodeText, Loaded } from "@/components/common";
import { ShareBar } from "@/components/ShareBar";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

function WindowSwitch({
  value,
  onChange,
}: Readonly<{ value: ActivityWindowSeconds; onChange: (seconds: ActivityWindowSeconds) => void }>) {
  return (
    <fieldset className="m-0 flex min-w-0 gap-0.5 rounded-lg border border-border bg-muted p-0.5 sm:w-72">
      <legend className="sr-only">{t("processActivity.window")}</legend>
      {ACTIVITY_WINDOWS.map((seconds) => (
        <label
          key={seconds}
          className={cn(
            "flex min-h-11 min-w-0 flex-1 cursor-pointer items-center justify-center rounded-md px-2 text-sm text-muted-foreground has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring hover:bg-accent hover:text-foreground",
            seconds === value &&
              "bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground",
          )}
        >
          <input
            type="radio"
            name="activity-window"
            className="sr-only"
            checked={seconds === value}
            onChange={() => onChange(seconds)}
          />
          {t(`processActivity.window.${seconds}`)}
        </label>
      ))}
    </fieldset>
  );
}

function Facts({ process }: Readonly<{ process: Process }>) {
  const { facts, sampler } = process;
  const rows: [string, string][] = [
    [t("processActivity.fact.uptime"), uptime(facts.uptime_seconds)],
    [t("processActivity.fact.threads"), String(facts.threads)],
    [
      t("processActivity.fact.children"),
      facts.top_children?.length ? `${facts.children} (${facts.top_children.join(", ")})` : String(facts.children),
    ],
    [t("processActivity.fact.memory"), megabytes(facts.rss_mb)],
  ];
  if (facts.peak_rss_mb != null) rows.push([t("processActivity.fact.peak"), megabytes(facts.peak_rss_mb)]);
  if (facts.open_files != null) rows.push([t("processActivity.fact.files"), String(facts.open_files)]);
  if (facts.parent_name) rows.push([t("processActivity.fact.parent"), facts.parent_name]);
  rows.push([
    t("processActivity.fact.sampler"),
    t("processActivity.sampler", {
      state: sampler.state,
      ms: sampler.interval_ms,
      percent: percent(sampler.overhead_percent),
    }),
  ]);
  return (
    <section aria-labelledby={`facts-${facts.pid}`} className="flex flex-col gap-2">
      <h4 id={`facts-${facts.pid}`} className="text-xs font-medium text-muted-foreground">
        {t("processActivity.factsTitle")}
      </h4>
      <dl className="grid grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] gap-x-4 gap-y-2.5 text-sm">
        {rows.map(([name, value]) => (
          <div key={name}>
            <dt className="text-xs text-muted-foreground">{name}</dt>
            <dd className="wrap-anywhere tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Note({ children }: Readonly<{ children: string }>) {
  return (
    <p role="note" className="rounded-lg border border-warn/40 px-2.5 py-2 text-sm">
      {children}
    </p>
  );
}

function Heads({ window }: Readonly<{ window: NonNullable<ReturnType<typeof windowOf>> }>) {
  const heads = window.heads ?? [];
  if (heads.length === 0) return null;
  const summary = heads.map((head) => `${headName(head)} ${percent(head.share * 100)}`).join(", ");
  return (
    <section className="flex flex-col gap-2">
      <h4 className="text-xs font-medium text-muted-foreground">{t("processActivity.headsTitle")}</h4>
      <div role="img" aria-label={summary} className="flex h-2.5 gap-0.5 overflow-hidden rounded">
        {heads.map((head) => (
          <span key={head.head} className="min-w-[3px] bg-foreground" style={{ flex: `${head.share} 1 0` }} />
        ))}
      </div>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {heads.map((head) => (
          <li key={head.head} className="flex items-center gap-1.5">
            <i aria-hidden="true" className="size-2.5 rounded-sm bg-foreground" />
            {headName(head)} <span className="font-semibold tabular-nums">{percent(head.share * 100)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function ProcessCard({ process, seconds }: Readonly<{ process: Process; seconds: ActivityWindowSeconds }>) {
  const { sampler, facts } = process;
  const window = windowOf(process, seconds);
  const sampled = sampler.state !== "off" && sampler.state !== "paused";
  const shares = sampled && window ? sharesOf(window) : null;
  const warming = sampled && window && window.covered_seconds + 1 < seconds;
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div className="flex flex-wrap items-baseline gap-x-2 font-semibold">
        {facts.name} {facts.role}
        <span className="text-xs font-normal text-muted-foreground">
          {t("processActivity.pid", { pid: facts.pid })}
        </span>
        {sampled && window && (
          <span className="ml-auto text-sm font-normal tabular-nums">
            {t("processActivity.cpu", { percent: percent(window.cpu_percent) })}
          </span>
        )}
      </div>
      {sampler.state === "off" && <Note>{t("processActivity.off")}</Note>}
      {sampler.state === "paused" && <Note>{t("processActivity.paused")}</Note>}
      {warming && window && (
        <Note>{t("processActivity.warming", { seen: Math.round(window.covered_seconds), total: seconds })}</Note>
      )}
      {sampled && sampler.precision === "estimated" && <Note>{t("processActivity.estimated")}</Note>}
      {sampled && window && (
        <div className="grid gap-4 @2xl:grid-cols-2 @2xl:gap-x-8">
          <section className="flex flex-col gap-2">
            <h4 className="text-xs font-medium text-muted-foreground">{t("processActivity.shareTitle")}</h4>
            {shares ? (
              <ShareBar shares={shares} />
            ) : (
              <p className="text-sm text-muted-foreground">{t("processActivity.noWork")}</p>
            )}
          </section>
          <Heads window={window} />
        </div>
      )}
      <Facts process={process} />
    </div>
  );
}

export function ProcessActivity() {
  const [seconds, setSeconds] = useState<ActivityWindowSeconds>(300);
  const activity = useActivity(seconds);
  return (
    <section
      aria-labelledby="process-activity"
      data-process-activity=""
      className="@container flex min-w-0 flex-col gap-2"
    >
      <h2 id="process-activity" className="text-ui font-medium">
        {t("processActivity.title")}
      </h2>
      <Loaded query={activity}>
        {(overview) => {
          const processes = [...(overview.report.processes ?? [])].sort(
            (a, b) => (windowOf(b, seconds)?.cpu_percent ?? -1) - (windowOf(a, seconds)?.cpu_percent ?? -1),
          );
          const [first, ...others] = processes;
          return (
            <div className="flex min-w-0 flex-col gap-4 rounded-lg border border-border bg-card p-3">
              <div className="flex flex-col gap-2 @xl:flex-row @xl:items-center @xl:justify-between">
                <p className="text-lg leading-snug text-pretty" aria-live="polite">
                  <CodeText text={overview.verdict} />
                </p>
                <WindowSwitch value={seconds} onChange={setSeconds} />
              </div>
              {first ? (
                <ProcessCard process={first} seconds={seconds} />
              ) : (
                <p className="rounded-lg border border-dashed border-border p-4 text-sm text-muted-foreground">
                  {t("processActivity.empty")}{" "}
                  <code className="rounded bg-muted px-1.5">{t("processActivity.emptyCommand")}</code>
                </p>
              )}
              {others.map((process) => (
                <details key={process.facts.pid} className="rounded-lg border border-border px-3">
                  <summary className="flex min-h-11 cursor-pointer items-center gap-2">
                    {process.facts.name} {process.facts.role}
                    <span className="text-xs text-muted-foreground">
                      {t("processActivity.pid", { pid: process.facts.pid })}
                    </span>
                    <span className="ml-auto text-sm tabular-nums">
                      {percent(windowOf(process, seconds)?.cpu_percent ?? 0)}
                    </span>
                  </summary>
                  <div className="pb-3">
                    <ProcessCard process={process} seconds={seconds} />
                  </div>
                </details>
              ))}
              {(overview.report.problems ?? []).length > 0 && (
                <ul className="text-xs text-muted-foreground">
                  {(overview.report.problems ?? []).map((problem) => (
                    <li key={problem}>{problem}</li>
                  ))}
                </ul>
              )}
            </div>
          );
        }}
      </Loaded>
    </section>
  );
}
