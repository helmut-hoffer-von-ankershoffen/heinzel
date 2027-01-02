import { ChevronLeft, PanelsTopLeft } from "lucide-react";
import { useParams } from "react-router";
import type { components } from "@/api/schema";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { format, t } from "@/i18n";
import { useWorkspaceCrew } from "./PersonalWorkflow";
import { placement, SourceLink, usePersonEvidence } from "./PersonEvidence";
import type { CrewMember } from "./workspaceCrew";

type Evidence = components["schemas"]["PersonalWorkflow"];
type Source = { kind: string; record: string; started?: string };

function recordIn(evidence: Evidence, { kind, record, started }: Source, member: CrewMember) {
  if (kind === "widget") {
    const widget = evidence.widgets?.find((row) => row.id === record);
    if (!widget || started) return null;
    const jobs = evidence.jobs.filter((job) => widget.job_ids.includes(job.id));
    const target = new URLSearchParams({ maker: member.id, widget: widget.id });
    return (
      <>
        <h1 className="text-xl font-semibold">{widget.title || t("workflow.widget.fallback")}</h1>
        <p>
          {placement(widget)} · {t("workflow.widget.saved", { when: format.dateTime(widget.updated_at) })}
        </p>
        {jobs.length > 0 && (
          <div>
            <h2 className="font-semibold">{t("workflow.widget.reports")}</h2>
            {jobs.map((job) => (
              <SourceLink key={job.id} member={member} kind="job" record={job.id}>
                {job.title}
              </SourceLink>
            ))}
          </div>
        )}
        {widget.on_today && !member.connection && (
          <PaneActions>
            <PaneAction icon={PanelsTopLeft} to={`/?${target}`}>
              {t("workflow.widget.open")}
            </PaneAction>
          </PaneActions>
        )}
      </>
    );
  }
  if (kind === "file" || kind === "connected") {
    const change = evidence.changes.find((row) => row.id === record && row.connected === (kind === "connected"));
    if (!change || started) return null;
    return (
      <>
        <h1 className="text-xl font-semibold">{t(`workflow.source.${kind}`)}</h1>
        <p className="font-medium">{change.path}</p>
        <p>
          {t(`workflow.crew.change.${change.what}`)} · {format.dateTime(change.at)}
        </p>
        {change.uncertain && <p>{t("workflow.crew.uncertain")}</p>}
      </>
    );
  }
  const job = evidence.jobs.find((row) => row.id === record);
  if (!job) return null;
  if (kind === "run" && started && job.last_run === started) {
    return (
      <>
        <h1 className="text-xl font-semibold">{t("workflow.source.run")}</h1>
        <p className="font-medium">{job.title}</p>
        <p>{t("workflow.crew.run", { when: format.dateTime(started) })}</p>
        {job.outcome && <p>{t(`workflow.crew.outcome.${job.outcome}`)}</p>}
      </>
    );
  }
  if (kind !== "job" && kind !== "watch") return null;
  const watches =
    kind === "watch" ? job.watches.filter((_, index) => started && job.watch_ids?.[index] === started) : job.watches;
  if (kind === "job" ? started : watches.length !== 1) return null;
  return (
    <>
      <h1 className="text-xl font-semibold">{t(`workflow.source.${kind}`)}</h1>
      <p className="font-medium">{job.title}</p>
      <p>
        {job.runs}
        {job.paused && <> · {t("workflow.crew.paused")}</>}
      </p>
      {watches.map((file, index) => (
        <p key={started ?? job.watch_ids?.[index] ?? file}>{t("workflow.crew.watches", { file })}</p>
      ))}
    </>
  );
}

function SourceRecord({ member, source }: Readonly<{ member: CrewMember; source: Source }>) {
  const query = usePersonEvidence(member);
  if (query.isPending || (member.connection && !query.isFetchedAfterMount))
    return <p>{t("workflow.crew.loadingEvidence")}</p>;
  const record = query.data && !query.isError && recordIn(query.data, source, member);
  if (!record) return <p>{t("workflow.source.unavailable")}</p>;
  return (
    <>
      {record}
      <p className="text-xs text-muted-foreground">{t("workflow.source.record", { id: source.record })}</p>
    </>
  );
}

/** Resolve every deep link through the roster and the owner's scoped metadata projection, including on reload. */
export function WorkflowSource() {
  const { workspace, session, kind, record, started } = useParams();
  const roster = useWorkspaceCrew();
  const mac = roster.workspaces.find((one) => one.id === workspace);
  const member = mac?.members.find((one) => one.id === session && one.canRead);
  const loading =
    workspace === "local" ? roster.sessions.isPending : roster.links.isPending || roster.neighbours.isPending;
  return (
    <article className="mx-auto w-full max-w-2xl space-y-3 px-4 py-4 sm:px-8">
      <div className="space-y-2 rounded-xl border border-border bg-card p-4 text-sm [overflow-wrap:anywhere]">
        {mac && member && kind && record ? (
          <>
            <p className="text-xs text-muted-foreground">
              {mac.name} · {member.name}
            </p>
            <SourceRecord
              key={JSON.stringify([workspace, session])}
              member={member}
              source={{ kind, record, started }}
            />
          </>
        ) : (
          <p>{t(loading ? "workflow.crew.loadingEvidence" : "workflow.source.unavailable")}</p>
        )}
      </div>
      <PaneActions>
        <PaneAction to="/contracts" icon={ChevronLeft}>
          {t("workflow.source.back")}
        </PaneAction>
      </PaneActions>
    </article>
  );
}
