import { ChevronDown, Hash, MessagesSquare, Network, Radio } from "lucide-react";
import { useId, useState } from "react";
import { type CrewNet, endsOf, idOf, type Line, lineId, useCrewNet } from "@/chat/inside/crew/net";
import { Net, type NetDot } from "@/components/net/Net";
import { Button } from "@/components/ui/button";
import { MoreLine } from "@/components/ui/nav-row";
import { SegmentedControl } from "@/components/ui/segmented";
import type { Address } from "@/crew/types";
import { ActivityFace } from "@/heinzel/ActivityFace";
import { format, t } from "@/i18n";
import { cn } from "@/lib/utils";

type Workspace = { id: string; name: string };
type Scope = { workspaces: Workspace[]; selected: string | null };
type Kind = "all" | "direct" | "topics";

function details(line: Line) {
  const count = t(line.messages === 1 ? "insideCrew.messages1" : "insideCrew.messages", { count: line.messages });
  const when =
    line.last && Number.isFinite(Date.parse(line.last)) && t("insideCrew.last", { when: format.dateTime(line.last) });
  return [
    line.other && t("workflow.comm.direct"),
    !line.other && line.messages > 0 && t("workflow.comm.published"),
    !line.other && line.follows && t("workflow.comm.subscribed"),
    count,
    when,
  ]
    .filter(Boolean)
    .join(" · ");
}

function communicationGraph(net: CrewNet, { workspaces, selected }: Scope, kind: Kind) {
  const places = new Map(workspaces.map((mac) => [mac.id, mac.name]));
  const home = places.get("local") || t("workflow.crew.thisMac");
  const name = (one: Address) =>
    t("crew.nameOn", {
      name: one.name || t("workflow.comm.unknown"),
      place: one.workspace ? places.get(one.workspace) || one.workspace_name || t("crew.elsewhere") : home,
    });
  const touches = (one: Address) => selected === null || (one.workspace || "local") === selected;
  const lines = net.lines.filter(
    (line) =>
      (touches(line.one) || (line.other && touches(line.other))) &&
      (kind === "all" || (line.other ? kind === "direct" : kind === "topics")),
  );
  const dots = new Map<string, NetDot>();
  const people = new Map(net.heinzels.map((one) => [idOf(one), one]));
  function addDot(id: string, title: string, topic: boolean, weight: number) {
    const existing = dots.get(id);
    if (existing) {
      existing.weight += weight;
      return;
    }
    dots.set(id, {
      id,
      title,
      size: 32,
      weight,
      drawing: (
        <span
          aria-hidden
          className={cn(
            "grid size-8 place-items-center border",
            topic
              ? "rounded-md border-primary/40 bg-accent text-primary"
              : "rounded-full border-border bg-card text-foreground",
          )}
        >
          {topic ? <Hash className="size-4" /> : <ActivityFace appearance={people.get(id)?.look} className="size-8!" />}
        </span>
      ),
    });
  }
  const rows = lines.map((line) => {
    const [source, target] = endsOf(line);
    const one = name(line.one);
    const other = line.other ? name(line.other) : target;
    addDot(source, one, false, line.messages);
    addDot(target, other, !line.other, line.messages);
    const title = line.other
      ? t("insideCrew.two", { one, other })
      : t("insideCrew.inTopic", { one, topic: line.topic });
    return { id: lineId(line), source, target, title, note: details(line), line };
  });
  return { home, rows, dots };
}

function Records({ workspaces, selected }: Readonly<Scope>) {
  const read = useCrewNet(null, null, "");
  const connectionGroup = useId();
  const [kind, setKind] = useState<Kind>("all");
  const [choice, setChoice] = useState<string | null>(null);
  const [limit, setLimit] = useState(5);
  if (read.isError || !read.data) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        {t(read.isPending ? "workflow.comm.loading" : "workflow.comm.unavailable")}
      </p>
    );
  }
  const net = read.data;
  const { home, rows, dots } = communicationGraph(net, { workspaces, selected }, kind);
  const chosen = rows.find((row) => row.id === choice);
  const dot = choice && dots.get(choice);
  const relevant = chosen
    ? [chosen]
    : dot
      ? rows.filter((row) => row.source === dot.id || row.target === dot.id)
      : rows;
  const pick = (id: string | null) => {
    setChoice(id);
    setLimit(5);
  };
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">
        {t("workflow.comm.scope", { workspace: home })}
      </p>
      <SegmentedControl<Kind>
        legend={t("workflow.comm.filter")}
        segments={[
          { value: "all", label: t("workflow.comm.all"), icon: Network },
          { value: "direct", label: t("workflow.comm.direct"), icon: MessagesSquare },
          { value: "topics", label: t("workflow.comm.topics"), icon: Hash },
        ]}
        value={kind}
        onSelect={(value) => {
          setKind(value);
          pick(null);
        }}
        selectOnArrow
      />
      {rows.length ? (
        <>
          <Net
            label={t("workflow.comm.title")}
            dots={[...dots.values()]}
            middle={dot ? dot.id : undefined}
            onOpen={pick}
            lines={rows.map(({ source, target, title, line, note, id }) => ({
              source,
              target,
              title: `${title} · ${note}`,
              dashed: line.follows && line.messages === 0,
              width: Math.min(1.5 + Math.log2(1 + line.messages), 7),
              chosen: chosen?.id === id || (dot ? source === dot.id || target === dot.id : false),
            }))}
            onLine={({ source, target }) => pick(`${source}>${target}`)}
          />
          {rows.some(({ line }) => !line.other) && (
            <p className="text-xs text-muted-foreground">{t("workflow.comm.legend")}</p>
          )}
          {(chosen || dot) && (
            <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
              <span role="status" className="text-sm font-medium [overflow-wrap:anywhere]">
                {dot ? t("workflow.comm.selected", { name: dot.title }) : chosen?.title}
              </span>
              <Button type="button" size="sm" className="min-h-11" onClick={() => pick(null)}>
                {t("workflow.comm.all")}
              </Button>
            </div>
          )}
          <fieldset className="min-w-0">
            <legend className="sr-only">{t("workflow.comm.title")}</legend>
            <ul className="divide-y divide-border">
              {relevant.slice(0, limit).map(({ id, line, title, note }) => {
                const Icon = line.other ? MessagesSquare : line.messages ? Hash : Radio;
                return (
                  <li key={id}>
                    <label className="flex min-h-11 min-w-0 cursor-pointer items-start gap-2 rounded-lg px-2 py-2 hover:bg-accent has-focus-visible:outline-2 has-focus-visible:outline-ring has-checked:bg-primary/10">
                      <input
                        type="radio"
                        name={connectionGroup}
                        checked={chosen?.id === id}
                        onChange={() => pick(id)}
                        className="mt-0.5 size-4 shrink-0 accent-primary"
                      />
                      <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                      <span className="min-w-0 [overflow-wrap:anywhere]">
                        <span className="block text-sm font-medium">{title}</span>
                        <span className="block text-xs text-muted-foreground">{note}</span>
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
          </fieldset>
          {relevant.length > limit && (
            <MoreLine open={false} onClick={() => setLimit(limit + 20)}>
              {t("notes.more")}
            </MoreLine>
          )}
        </>
      ) : (
        <p className="text-sm text-muted-foreground">{t("workflow.comm.empty")}</p>
      )}
      {net.left_out > 0 && (
        <p className="text-xs text-muted-foreground">{t("workflow.comm.omitted", { count: net.left_out })}</p>
      )}
      {net.missing.length > 0 && <p className="text-xs text-muted-foreground">{t("workflow.comm.missing")}</p>}
      {workspaces.length > 1 && <p className="text-xs text-muted-foreground">{t("insideCrew.elsewhere")}</p>}
    </div>
  );
}

export function WorkflowCommunication(props: Readonly<Scope>) {
  const [open, setOpen] = useState(false);
  return (
    <section className="min-w-0 divide-y divide-border rounded-xl border border-border bg-card">
      <h3>
        <Button
          variant="ghost"
          type="button"
          aria-expanded={open}
          aria-controls="workflow-communication"
          onClick={() => setOpen(!open)}
          className="flex h-auto min-h-12 w-full justify-start gap-3 p-3 text-left"
        >
          <span className="grid size-10 shrink-0 place-items-center rounded-lg border border-border bg-muted/40 text-primary">
            <Network aria-hidden />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block font-semibold">{t("workflow.comm.title")}</span>
            <span className="block text-xs font-normal text-muted-foreground">{t("workflow.comm.summary")}</span>
          </span>
          <ChevronDown aria-hidden className={cn("text-muted-foreground", !open && "-rotate-90")} />
        </Button>
      </h3>
      <div id="workflow-communication" hidden={!open} className="p-3">
        {open && <Records key={props.selected} {...props} />}
      </div>
    </section>
  );
}
