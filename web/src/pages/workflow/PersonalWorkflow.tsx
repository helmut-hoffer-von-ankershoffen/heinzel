// The owner's Macs and their personal Heinzels, grouped by the workspace that supplied the evidence.
import { ChevronDown, Laptop, Layers, Monitor } from "lucide-react";
import { useState } from "react";
import { useHeinzelSessions } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { ActivityFace } from "@/heinzel/ActivityFace";
import { format, t } from "@/i18n";
import { cn } from "@/lib/utils";
import { useNeighbours, useWorkspaces } from "@/workspaces/workspaces";
import { PersonEvidence } from "./PersonEvidence";
import { WorkflowCommunication } from "./WorkflowCommunication";
import { type CrewMember, workspaceCrew } from "./workspaceCrew";

function CrewBranch({ member, first }: Readonly<{ member: CrewMember; first: boolean }>) {
  const [open, setOpen] = useState(first);
  return (
    <li className="relative min-w-0 pl-4 before:absolute before:top-6 before:left-0 before:h-px before:w-4 before:bg-border">
      <Button
        variant="ghost"
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex h-auto min-h-12 w-full items-center gap-2 rounded-lg px-2 text-left hover:bg-accent focus-visible:outline-primary"
      >
        <ActivityFace appearance={member.look} className="size-9! shrink-0 overflow-hidden rounded-full bg-muted" />
        <span className="min-w-0 flex-1 font-medium [overflow-wrap:anywhere]">{member.name}</span>
        <ChevronDown aria-hidden className={cn("size-4 shrink-0 text-muted-foreground", !open && "-rotate-90")} />
      </Button>
      {open && (
        <div className="mt-1 mb-3 ml-4 border-l border-border pl-3">
          <PersonEvidence member={member} />
        </div>
      )}
    </li>
  );
}

export function useWorkspaceCrew() {
  const sessions = useHeinzelSessions(true, 20_000);
  const links = useWorkspaces();
  const neighbours = useNeighbours();
  const workspaces = workspaceCrew(
    links.isError ? undefined : links.data,
    sessions.isError ? [] : (sessions.data?.sessions ?? []),
    neighbours.isError ? [] : (neighbours.data ?? []),
  );
  return { sessions, links, neighbours, workspaces };
}

export function PersonalWorkflow({ roster }: Readonly<{ roster: ReturnType<typeof useWorkspaceCrew> }>) {
  const { sessions, links, neighbours, workspaces } = roster;
  const [chosen, setChosen] = useState<string | null>(null);
  const selected = workspaces.some((mac) => mac.id === chosen) ? chosen : null;
  const visible = selected ? workspaces.filter((mac) => mac.id === selected) : workspaces;
  const filterClass = (on: boolean) =>
    cn(
      "relative inline-flex min-h-12 min-w-12 cursor-pointer items-center gap-1.5 rounded-full border px-3 text-sm [overflow-wrap:anywhere] has-focus-visible:outline-2 has-focus-visible:outline-ring",
      on ? "border-primary/50 bg-primary/10 font-medium text-foreground" : "border-border bg-card hover:bg-accent",
    );
  return (
    <section aria-labelledby="crew-graph-title" className="min-w-0 space-y-3">
      <h2 id="crew-graph-title" className="text-xl font-semibold tracking-tight">
        {t("workflow.crew.title")}
      </h2>
      {workspaces.length > 1 && (
        <fieldset className="flex min-w-0 flex-wrap gap-2">
          <legend className="sr-only">{t("workflow.crew.filter")}</legend>
          {[{ id: "", name: t("workflow.crew.all") }, ...workspaces].map((option) => (
            <label key={option.id} className={filterClass((selected ?? "") === option.id)}>
              <input
                type="radio"
                name="workflow-workspace"
                value={option.id}
                checked={(selected ?? "") === option.id}
                onChange={() => setChosen(option.id || null)}
                className="absolute inset-0 m-0 size-full cursor-pointer opacity-0"
              />
              {!option.id && <Layers aria-hidden className="size-4" />}
              {option.name}
            </label>
          ))}
        </fieldset>
      )}
      <WorkflowCommunication workspaces={workspaces} selected={selected} />
      <div className="grid items-start gap-3 [grid-template-columns:repeat(auto-fit,minmax(min(100%,17rem),1fr))]">
        {visible.map((mac) => {
          const Icon = mac.local ? Laptop : Monitor;
          const missing = mac.local ? sessions.isError : neighbours.isError;
          const loading = mac.local ? sessions.isPending : neighbours.isPending;
          return (
            <section
              key={mac.id}
              aria-label={mac.name}
              className="min-w-0 overflow-hidden rounded-xl border border-border bg-card"
            >
              <header className="flex items-center gap-3 border-b border-border bg-muted/40 p-3">
                <span className="grid size-10 shrink-0 place-items-center rounded-lg border border-border bg-card">
                  <Icon aria-hidden className="size-5 text-primary" />
                </span>
                <div className="min-w-0">
                  <h3 className="font-semibold [overflow-wrap:anywhere]">{mac.name}</h3>
                  <p className="text-xs text-muted-foreground">
                    {mac.local
                      ? t("workflow.crew.here")
                      : mac.online
                        ? t("workflow.crew.connected")
                        : mac.heard
                          ? t("workflow.crew.lastHeard", { when: format.dateTime(mac.heard) })
                          : t("workflow.crew.offline")}
                  </p>
                </div>
              </header>
              {mac.members.length ? (
                <ul className="mx-3 my-2 border-l border-border">
                  {mac.members.map((member, index) => (
                    <CrewBranch key={member.id} member={member} first={index === 0} />
                  ))}
                </ul>
              ) : (
                <p className="p-3 text-sm text-muted-foreground">
                  {missing
                    ? t("workflow.crew.unavailable")
                    : loading
                      ? t("workflow.crew.loading")
                      : t("workflow.crew.empty")}
                </p>
              )}
            </section>
          );
        })}
      </div>
      {(links.isError || neighbours.isError) && (
        <p className="text-sm text-muted-foreground">{t("workflow.crew.listUnavailable")}</p>
      )}
    </section>
  );
}
