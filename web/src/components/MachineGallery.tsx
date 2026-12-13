// The computer's readings over every workspace the app knows (iCloud and added ones), local first: swipe, dots, arrows,
// Left and Right. Only the app holds the sign-ins, so it reads each workspace and the page gets the answer; a browser
// has no such list and shows the current computer alone. Another workspace is read only while its slide shows.
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import type { SchemaStatusEntry, SchemaWidgetEntry } from "@/api/client";
import { keys } from "@/api/keys";
import { ViewSwitcher } from "@/components/WidgetViews";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

export const MACHINE_ENTRY = "resource:machine";
/** The app gives up after six seconds; this also ends the wait if its answer never comes. */
export const MACHINE_TIMEOUT = 10_000;
const REFRESH = 30_000;

type Kind = "status" | "widgets";
type State = "checking" | "unreachable" | "signin" | "unsupported";
export type Machine = { id: string; name: string; local: boolean; current: boolean };
export type RemoteEntry = Partial<Pick<SchemaStatusEntry, "item">> & Partial<Pick<SchemaWidgetEntry, "widget">>;
type Reading = { state: "ok"; entry: RemoteEntry } | { state: Exclude<State, "checking"> };
type Bridge = {
  machines?: () => Promise<Machine[]>;
  machine?: (id: string, kind: Kind) => Promise<Reading>;
};

const bridge = (): Bridge | undefined =>
  (window as Window & { heinzelDesktop?: { workspaces?: Bridge } }).heinzelDesktop?.workspaces;

const ARROWS = "size-6 pointer-coarse:size-11 aria-disabled:cursor-default aria-disabled:text-muted-foreground/30";

/** The pane's lines are inset, a card's content is not; the name and notes above and below follow them. */
export function MachineNote({ state, inset }: { state: State; inset?: boolean }) {
  return (
    <p className={cn("py-1.5 text-xs text-muted-foreground", inset && "px-2.5")}>{t(`contrib.machines.${state}`)}</p>
  );
}

function read(id: string, kind: Kind): Promise<Reading> {
  const answer = bridge()?.machine?.(id, kind) ?? Promise.reject(new Error("no app"));
  const late = new Promise<Reading>((resolve) =>
    window.setTimeout(() => resolve({ state: "unreachable" }), MACHINE_TIMEOUT),
  );
  return Promise.race([answer, late]).catch((): Reading => ({ state: "unreachable" }));
}

function Remote({
  machine,
  kind,
  active,
  children,
}: Readonly<{ machine: Machine; kind: Kind; active: boolean; children: (entry: RemoteEntry) => ReactNode }>) {
  const reading = useQuery({
    queryKey: keys.app.machine(machine.id, kind),
    queryFn: () => read(machine.id, kind),
    enabled: active,
    staleTime: REFRESH / 3,
    refetchInterval: active ? REFRESH : false,
    retry: false,
  }).data;
  const inset = kind === "status";
  if (!reading) return <MachineNote state="checking" inset={inset} />;
  return reading.state === "ok" ? children(reading.entry) : <MachineNote state={reading.state} inset={inset} />;
}

export function MachineGallery({
  kind,
  title,
  current,
  remote,
}: Readonly<{ kind: Kind; title: string; current: ReactNode; remote: (entry: RemoteEntry) => ReactNode }>) {
  const [picked, setPicked] = useState<string | null>(null);
  const machines = useQuery({
    queryKey: keys.app.machines,
    queryFn: async () => (await bridge()?.machines?.()) ?? [],
    enabled: Boolean(bridge()?.machines),
    refetchInterval: REFRESH,
    retry: false,
  }).data;
  if (!machines?.some((machine) => !machine.current)) return current;
  // This computer first, so it is what shows until another is picked; the app already sorted the rest by name.
  const ordered = [...machines].sort((a, b) => Number(b.local) - Number(a.local));
  const views = ordered.map((machine) => ({
    id: machine.id,
    label: machine.local ? t("contrib.machines.thisComputer", { name: machine.name }) : machine.name,
    widget: machine,
  }));
  const index = Math.max(
    0,
    views.findIndex((view) => view.id === picked),
  );
  return (
    <ViewSwitcher
      title={title}
      views={views}
      index={index}
      choose={(next) => setPicked(views[next]?.id ?? null)}
      arrows={ARROWS}
    >
      {(machine, active) => (
        <div className="flex min-w-0 flex-col gap-1">
          <p className={cn("truncate text-xs font-medium", kind === "status" && "px-2.5")}>
            {machine.local ? t("contrib.machines.thisComputer", { name: machine.name }) : machine.name}
          </p>
          {machine.current ? (
            current
          ) : (
            <Remote machine={machine} kind={kind} active={active}>
              {remote}
            </Remote>
          )}
        </div>
      )}
    </ViewSwitcher>
  );
}
