import { useQuery } from "@tanstack/react-query";
import { CalendarClock, ChevronDown, ChevronRight, FilePenLine, FileSearch, PanelsTopLeft } from "lucide-react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { PaneAction, PaneActions } from "@/components/PaneActions";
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

export function usePersonEvidence({ connection, id }: CrewMember) {
  return useQuery({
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
}

type Widget = components["schemas"]["WorkflowWidget"];

export function placement(widget: Widget) {
  if (widget.status === "hidden") return t("workflow.widget.hidden");
  const labels = [];
  if (widget.on_today && widget.on_top) labels.push(t("workflow.widget.both"));
  else if (widget.on_today) labels.push(t("workflow.widget.today"));
  else if (widget.on_top) labels.push(t("workflow.widget.top"));
  if (widget.on_device) labels.push(t("workflow.widget.device"));
  if (widget.status === "needs_approval") labels.push(t("workflow.widget.needs_approval"));
  return labels.join(" · ") || t("workflow.widget.placed");
}

export function SourceLink({
  member,
  kind,
  record,
  started,
  children,
}: Readonly<{
  member: CrewMember;
  kind: "job" | "watch" | "run" | "file" | "connected" | "widget";
  record: string;
  started?: string;
  children: string;
}>) {
  const identity = [member.connection ?? "local", member.id, kind, record];
  if (started) identity.push(started);
  return (
    <PaneActions words="all" className="mt-0 border-0 p-0">
      <PaneAction
        ghost
        icon={kind === "watch" ? FileSearch : ChevronRight}
        to={`/contracts/source/${identity.map(encodeURIComponent).join("/")}`}
        className="h-auto min-h-11 w-full justify-start whitespace-normal px-1 text-left"
      >
        {children}
      </PaneAction>
    </PaneActions>
  );
}

function RecordedEvidence({ member }: Readonly<{ member: CrewMember }>) {
  const query = usePersonEvidence(member);
  if (query.isError) return <Notice member={member} />;
  if (!query.data || (member.connection && !query.isFetchedAfterMount))
    return <p className="py-2 text-xs text-muted-foreground">{t("workflow.crew.loadingEvidence")}</p>;
  const evidence = query.data;
  const widgets = evidence.widgets ?? [];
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
                    <SourceLink member={member} kind="job" record={job.id}>
                      {job.paused ? `${job.runs} · ${t("workflow.crew.paused")}` : job.runs}
                    </SourceLink>
                    {job.watches.map((file, index) =>
                      job.watch_ids?.[index] ? (
                        <SourceLink
                          key={job.watch_ids[index]}
                          member={member}
                          kind="watch"
                          record={job.id}
                          started={job.watch_ids[index]}
                        >
                          {t("workflow.crew.watches", { file })}
                        </SourceLink>
                      ) : (
                        <p key={file}>{t("workflow.crew.watches", { file })}</p>
                      ),
                    )}
                    {job.last_run ? (
                      <SourceLink member={member} kind="run" record={job.id} started={job.last_run}>
                        {[
                          t("workflow.crew.run", { when: format.dateTime(job.last_run) }),
                          job.outcome && t(`workflow.crew.outcome.${job.outcome}`),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </SourceLink>
                    ) : (
                      <p className="px-1 text-xs text-muted-foreground">{t("workflow.crew.noRun")}</p>
                    )}
                  </div>
                </details>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">{t("workflow.crew.noJobs")}</p>
        )}
      </div>
      {widgets.length > 0 && (
        <div>
          <h4 className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold">
            <PanelsTopLeft aria-hidden className="size-4 text-primary" />
            {t("workflow.widget.heading")}
          </h4>
          <ul className="space-y-2">
            {widgets.map((widget) => (
              <li key={widget.id} className="border-l-2 border-primary/50 pl-2.5">
                <SourceLink member={member} kind="widget" record={widget.id}>
                  {widget.title || t("workflow.widget.fallback")}
                </SourceLink>
                <p className="text-xs text-muted-foreground">
                  {placement(widget)} · {t("workflow.widget.saved", { when: format.dateTime(widget.updated_at) })}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <h4 className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold">
          <FilePenLine aria-hidden className="size-4 text-ok" />
          {t("workflow.crew.observed")}
        </h4>
        {evidence.changes.length ? (
          <ul className="space-y-1.5">
            {evidence.changes.map((change) => (
              <li key={change.id} className="border-l-2 border-ok/60 pl-2.5">
                <SourceLink member={member} kind={change.connected ? "connected" : "file"} record={change.id}>
                  {change.path}
                </SourceLink>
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
