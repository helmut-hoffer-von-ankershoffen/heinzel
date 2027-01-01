import { useQuery } from "@tanstack/react-query";
import { CalendarClock, ChevronDown, FilePenLine, FileSearch } from "lucide-react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { format, t } from "@/i18n";
import type { CrewMember } from "./workspaceCrew";

function Notice({ member }: Readonly<{ member: CrewMember }>) {
  const notice = member.notice;
  const jobs = new Map((notice?.jobs ?? []).map((job) => [JSON.stringify([job.title, job.runs]), job]));
  const wakes = [...new Set(notice?.wakes ?? [])];
  return (
    <div className="space-y-2 text-sm">
      {notice && (
        <>
          <p className="text-xs text-muted-foreground">
            {t("workflow.crew.asOf", { when: format.dateTime(notice.as_of) })}
          </p>
          {(notice.jobs.length > 0 || (notice.wakes?.length ?? 0) > 0) && (
            <>
              <h4 className="text-xs font-semibold">{t("workflow.crew.declared")}</h4>
              <ul className="space-y-2">
                {[...jobs].map(([key, job]) => (
                  <li key={key} className="[overflow-wrap:anywhere]">
                    <span className="font-medium">{job.title}</span>
                    <span className="block text-xs text-muted-foreground">{job.runs}</span>
                  </li>
                ))}
                {wakes.map((wake) => (
                  <li key={wake}>{wake}</li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
      <p className="text-xs text-muted-foreground">{t("workflow.crew.noEvidence")}</p>
    </div>
  );
}

export function PersonEvidence({ member }: Readonly<{ member: CrewMember }>) {
  return member.canRead ? <RecordedEvidence member={member} /> : <Notice member={member} />;
}

function RecordedEvidence({ member }: Readonly<{ member: CrewMember }>) {
  const { connection, id } = member;
  const query = useQuery({
    queryKey: keys.heinzel.workflow(connection, id),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/heinzel/workflow", {
          ...(connection
            ? {
                baseUrl: `${window.location.origin}/api/there/${encodeURIComponent(connection)}/${encodeURIComponent(id)}`,
              }
            : {}),
          params: { query: { session_id: id } },
          signal,
        }),
      ),
    gcTime: 0,
    staleTime: 0,
    refetchInterval: 30_000,
    retry: false,
  });
  if (query.isError) return <Notice member={member} />;
  if (!query.data || (connection && !query.isFetchedAfterMount))
    return <p className="py-2 text-xs text-muted-foreground">{t("workflow.crew.loadingEvidence")}</p>;
  const evidence = query.data;
  return (
    <div className="space-y-4 pb-1 text-sm [overflow-wrap:anywhere]">
      <div>
        <h4 className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold">
          <CalendarClock aria-hidden className="size-4 text-primary" />
          {t("workflow.crew.declared")}
        </h4>
        {evidence.jobs.length ? (
          <ul className="space-y-2">
            {evidence.jobs.map((job) => (
              <li key={job.id} className="rounded-md border border-dashed border-border">
                <details open className="group/job">
                  <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 rounded-md px-2.5 font-medium hover:bg-accent [&::-webkit-details-marker]:hidden">
                    {job.title}
                    <ChevronDown
                      aria-hidden
                      className="size-3.5 shrink-0 -rotate-90 text-muted-foreground group-open/job:rotate-0"
                    />
                  </summary>
                  <div className="px-2.5 pb-2">
                    <p className="text-xs text-muted-foreground">
                      {job.runs}
                      {job.paused && <> · {t("workflow.crew.paused")}</>}
                    </p>
                    {job.watches.map((file) => (
                      <p key={file} className="mt-1 flex items-start gap-1.5 text-xs">
                        <FileSearch aria-hidden className="size-3.5 shrink-0" />
                        {t("workflow.crew.watches", { file })}
                      </p>
                    ))}
                    <p className="mt-1 text-xs text-muted-foreground">
                      {job.last_run
                        ? t("workflow.crew.run", { when: format.dateTime(job.last_run) })
                        : t("workflow.crew.noRun")}
                      {job.outcome && <> · {t(`workflow.crew.outcome.${job.outcome}`)}</>}
                    </p>
                  </div>
                </details>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">{t("workflow.crew.noJobs")}</p>
        )}
      </div>
      <div>
        <h4 className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold">
          <FilePenLine aria-hidden className="size-4 text-ok" />
          {t("workflow.crew.observed")}
        </h4>
        {evidence.changes.length ? (
          <ul className="space-y-1.5">
            {evidence.changes.map((change) => (
              <li key={change.id} className="border-l-2 border-ok/60 pl-2.5">
                <p className="font-medium">{change.path}</p>
                <p className="text-xs text-muted-foreground">
                  {t(`workflow.crew.change.${change.what}`)} · {format.dateTime(change.at)}
                  {change.connected && <> · {t("workflow.crew.connectedFile")}</>}
                  {change.uncertain && <> · {t("workflow.crew.uncertain")}</>}
                </p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">{t("workflow.crew.noChanges")}</p>
        )}
        {evidence.more && <p className="mt-1 text-xs text-muted-foreground">{t("workflow.crew.more")}</p>}
      </div>
    </div>
  );
}
