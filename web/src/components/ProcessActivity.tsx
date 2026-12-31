// The Doctor page's "Process activity" section (ADR 0184): the verdict first, a window switch, one stacked share bar
// of where the CPU time goes, who asked, and the process facts. One card per reporting hz process.
import { useEffect, useState } from "react";
import { ACTIVITY_WINDOWS, type ActivityOverview, type ActivityWindowSeconds, useActivity } from "@/api/activity";
import { type About, AboutLine } from "@/components/AboutNumbers";
import {
  type ActivityWindow,
  headName,
  legendWords,
  megabytes,
  type Process,
  percent,
  ranked,
  sharesOf,
  uptime,
  windowOf,
} from "@/components/activityView";
import { CodeText, Loaded } from "@/components/common";
import { ShareBar } from "@/components/ShareBar";
import { t } from "@/i18n";
import { useSearchParams } from "@/lib/address";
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

function Facts({ process, about }: Readonly<{ process: Process; about?: About }>) {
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
      <AboutLine about={about}>
        <h4 id={`facts-${facts.pid}`} className="text-xs font-medium text-muted-foreground">
          {t("processActivity.factsTitle")}
        </h4>
      </AboutLine>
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

function Heads({ window, about }: Readonly<{ window: NonNullable<ReturnType<typeof windowOf>>; about?: About }>) {
  const heads = window.heads ?? [];
  if (heads.length === 0) return null;
  const summary = heads.map((head) => `${headName(head)} ${percent(head.share * 100)}`).join(", ");
  return (
    <section className="flex flex-col gap-2">
      <AboutLine about={about}>
        <h4 className="text-xs font-medium text-muted-foreground">{t("processActivity.headsTitle")}</h4>
      </AboutLine>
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

const CELL = "p-2 @max-xl:p-0";

/** Every kind of work of one process in the window, by its whole name, busiest first (the detail page only). */
function AllWork({ window }: Readonly<{ window: ActivityWindow }>) {
  const buckets = ranked(window);
  if (buckets.length === 0) return null;
  return (
    <section className="flex flex-col gap-2">
      <h4 className="text-xs font-medium text-muted-foreground">{t("processActivity.allWork")}</h4>
      <div className="overflow-x-auto rounded-lg border border-border">
        <table data-all-work="" className="w-full text-left text-sm @max-xl:block">
          <thead className="bg-muted text-xs text-muted-foreground @max-xl:sr-only">
            <tr>
              <th scope="col" className="p-2">
                {t("processActivity.column.work")}
              </th>
              <th scope="col" className="p-2">
                {t("processActivity.column.kind")}
              </th>
              <th scope="col" className="p-2">
                {t("processActivity.column.plugin")}
              </th>
              <th scope="col" className="p-2 text-right">
                {t("processActivity.column.cpu")}
              </th>
              <th scope="col" className="p-2 text-right">
                {t("processActivity.column.share")}
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border @max-xl:block">
            {buckets.map((bucket) => {
              const [name] = legendWords(bucket);
              const kind = bucket.kind === "other" ? null : t(`processActivity.kind.${bucket.kind}`);
              return (
                <tr
                  key={`${bucket.kind} ${bucket.name}`}
                  className="align-top @max-xl:flex @max-xl:flex-wrap @max-xl:gap-x-3 @max-xl:p-2"
                >
                  <td className={cn(CELL, "wrap-anywhere @max-xl:w-full @max-xl:font-medium")}>
                    {name}
                    {name !== bucket.name && (
                      <span className="block font-mono text-xs text-muted-foreground">{bucket.name}</span>
                    )}
                  </td>
                  <td className={cn(CELL, "text-muted-foreground")}>{kind ?? bucket.kind}</td>
                  <td className={cn(CELL, "text-muted-foreground")}>{bucket.plugin ?? t("processActivity.core")}</td>
                  <td className={cn(CELL, "text-right tabular-nums")}>{percent(bucket.cpu_percent)}</td>
                  <td className={cn(CELL, "text-right font-semibold tabular-nums")}>
                    {`${Math.round(bucket.share * 100)}%`}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

type Compute = NonNullable<ActivityOverview["compute"]>;

/** CPU time of everything Heinzel runs, by kind of process (the detail page only). */
function ComputeTable({ compute, about }: Readonly<{ compute: Compute; about?: About }>) {
  const families = compute.families ?? [];
  const busy = families.some((family) => family.cpu_seconds > 0);
  return (
    <section id="compute" aria-labelledby="compute-title" className="flex scroll-mt-4 flex-col gap-2">
      <AboutLine about={about}>
        <h2 id="compute-title" className="text-ui font-medium">
          {t(compute.estimated ? "processActivity.computeEstimated" : "processActivity.compute")}
        </h2>
      </AboutLine>
      {busy ? (
        <div className="overflow-x-auto rounded-lg border border-border bg-card">
          <table data-compute="" className="w-full text-left text-sm">
            <thead className="bg-muted text-xs text-muted-foreground">
              <tr>
                <th scope="col" className="p-2">
                  {t("processActivity.column.kind")}
                </th>
                <th scope="col" className="p-2 text-right whitespace-nowrap">
                  {t("processActivity.column.processes")}
                </th>
                {/* A narrow column drops the seconds; the percent of one core says the same. */}
                <th scope="col" className="p-2 text-right whitespace-nowrap @max-md:hidden">
                  {t("processActivity.column.cpuTime")}
                </th>
                <th scope="col" className="p-2 text-right whitespace-nowrap">
                  {t("processActivity.column.cpu")}
                </th>
                <th scope="col" className="p-2 text-right whitespace-nowrap">
                  {t("processActivity.column.share")}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {families.flatMap((family) => [
                <tr key={family.name} data-compute-family={family.name}>
                  <th scope="row" className="p-2 text-left font-medium">
                    {family.name}
                  </th>
                  <td className="p-2 text-right whitespace-nowrap tabular-nums">{family.processes}</td>
                  <td className="p-2 text-right whitespace-nowrap tabular-nums @max-md:hidden">{`${family.cpu_seconds.toFixed(1)} s`}</td>
                  <td className="p-2 text-right whitespace-nowrap tabular-nums">{percent(family.cpu_percent)}</td>
                  <td className="p-2 text-right font-semibold whitespace-nowrap tabular-nums">{`${Math.round(family.share * 100)}%`}</td>
                </tr>,
                // Every member by name, who started it, and its own share: "Other" is never a black box.
                ...(family.members ?? []).map((member) => (
                  <tr key={`${family.name} ${member.pid}`} data-compute-member="" className="text-muted-foreground">
                    <td className="py-1.5 pr-2 pl-5 wrap-anywhere">
                      <span className="text-foreground">{member.name}</span>
                      {member.process !== member.name && (
                        <span className="ml-1.5 font-mono text-xs">{member.process}</span>
                      )}
                      {member.parent && (
                        <span className="block text-xs">
                          {t("processActivity.member.parent", { parent: member.parent })}
                        </span>
                      )}
                    </td>
                    <td className="p-2 text-right text-xs whitespace-nowrap tabular-nums">
                      {t("processActivity.pid", { pid: member.pid })}
                    </td>
                    <td className="p-2 text-right whitespace-nowrap tabular-nums @max-md:hidden">{`${member.cpu_seconds.toFixed(1)} s`}</td>
                    <td className="p-2 text-right whitespace-nowrap tabular-nums">{percent(member.cpu_percent)}</td>
                    <td className="p-2 text-right whitespace-nowrap tabular-nums">{`${Math.round(member.share * 100)}%`}</td>
                  </tr>
                )),
              ])}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">{t("processActivity.computeNone")}</p>
      )}
    </section>
  );
}

function ProcessCard({
  process,
  seconds,
  about,
  detailed = false,
}: Readonly<{
  process: Process;
  seconds: ActivityWindowSeconds;
  about?: ActivityOverview["about"];
  detailed?: boolean;
}>) {
  const { sampler, facts } = process;
  // Each process writes its own figures: when it last did is when they were read.
  const read = (lines?: About) => lines && { ...lines, read_at: process.sampled_at };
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
            <AboutLine about={read(sampler.precision === "estimated" ? about?.work_estimated : about?.work)}>
              <h4 className="text-xs font-medium text-muted-foreground">{t("processActivity.shareTitle")}</h4>
            </AboutLine>
            {shares ? (
              <ShareBar shares={shares} />
            ) : (
              <p className="text-sm text-muted-foreground">{t("processActivity.noWork")}</p>
            )}
          </section>
          <Heads window={window} about={read(about?.heads)} />
        </div>
      )}
      {detailed && sampled && window && <AllWork window={window} />}
      <Facts process={process} about={about?.process} />
    </div>
  );
}

/** The Doctor's process activity: a section of the Doctor page, or (`detailed`) the whole of its own page, with every
 *  kind of work by its whole name and compute by kind, which the Today card opens (`/doctor/activity`). */
export function ProcessActivity({ detailed = false }: Readonly<{ detailed?: boolean }>) {
  const [seconds, setSeconds] = useState<ActivityWindowSeconds>(300);
  const activity = useActivity(seconds);
  const [params] = useSearchParams();
  const show = detailed ? params.get("show") : null;
  const loaded = Boolean(activity.data);
  // The compute view of the Today card opens this page at compute by kind.
  useEffect(() => {
    if (show === "compute" && loaded) document.getElementById("compute")?.scrollIntoView({ block: "start" });
  }, [show, loaded]);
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
            <>
              <div className="flex min-w-0 flex-col gap-4 rounded-lg border border-border bg-card p-3">
                <div className="flex flex-col gap-2 @xl:flex-row @xl:items-center @xl:justify-between">
                  <p className="text-lg leading-snug text-pretty" aria-live="polite">
                    <CodeText text={overview.verdict} />
                  </p>
                  <WindowSwitch value={seconds} onChange={setSeconds} />
                </div>
                {first ? (
                  <ProcessCard process={first} seconds={seconds} about={overview.about} detailed={detailed} />
                ) : (
                  <p className="rounded-lg border border-dashed border-border p-4 text-sm text-muted-foreground">
                    {t("processActivity.empty")}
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
                      <ProcessCard process={process} seconds={seconds} about={overview.about} detailed={detailed} />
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
              {detailed && overview.compute && (
                <ComputeTable compute={overview.compute} about={overview.about?.compute} />
              )}
            </>
          );
        }}
      </Loaded>
    </section>
  );
}
