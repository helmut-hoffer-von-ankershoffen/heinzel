// What modules contribute to the app (ADR 0056): status items (footer, sidebar), header actions and Today widgets.
// A module sends data only, in closed shapes this file renders; it never ships code. Each list is fetched once, then
// each entry at its own refresh, so a slow or failing one never holds up the rest. What a click does comes from the
// server: a write runs only after the person confirms the exact `hz …` call the server built.
import { hashKey, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlarmClock,
  ArrowRight,
  ArrowUpRight,
  Bell,
  BriefcaseBusiness,
  Calendar,
  CalendarClock,
  ChartLine,
  CircleAlert,
  CircleCheck,
  Clock,
  Cloud,
  CloudDrizzle,
  CloudFog,
  CloudLightning,
  CloudRain,
  CloudSnow,
  CloudSun,
  Code,
  FileText,
  GitPullRequest,
  Globe,
  Heart,
  Inbox,
  Info,
  Link as LinkIcon,
  ListChecks,
  type LucideIcon,
  Mail,
  MessageSquare,
  Moon,
  PartyPopper,
  Play,
  Rocket,
  ShipWheel,
  Star,
  Sun,
  Terminal,
  Timer,
  Users,
  Video,
  Wind,
  X,
  Zap,
} from "lucide-react";
import {
  type ComponentProps,
  type ReactNode,
  type RefObject,
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router";
import {
  api,
  problem,
  type SchemaActionEntry,
  type SchemaContributionInfo,
  type SchemaOperationCall,
  type SchemaStatusEntry,
  type SchemaStatusItem,
  type SchemaWidgetEntry,
  unwrap,
} from "@/api/client";
import { keys } from "@/api/keys";
import { token } from "@/api/token";
import type { AskHeinzel } from "@/chat/askHeinzel";
import { AboutHead, AboutNumbers, aboutText, CARD_HEAD, CARD_SIGN } from "@/components/AboutNumbers";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { ChartBody, Sparkline } from "@/components/ChartBody";
import { CommandDialog } from "@/components/CommandDialog";
import { ContributionToggle } from "@/components/ContributionToggle";
import { FooterItem, stateOf } from "@/components/FooterItem";
import { FooterPart } from "@/components/FooterLayout";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { HeinzelFace } from "@/components/HeinzelFace";
import { HideFailed, HideToast, useWidgetVisibility } from "@/components/HiddenWidgets";
import { MACHINE_ENTRY, MachineGallery, MachineNote, type RemoteEntry } from "@/components/MachineGallery";
import { OperationDialog } from "@/components/OperationDialog";
import { PaneAction, PaneActions, PaneChrome, PaneLeave, PaneTitle } from "@/components/PaneActions";
import { ownIcon } from "@/components/PluginIcon";
import { Progress } from "@/components/Progress";
import { ShareBar } from "@/components/ShareBar";
import { StatusLines } from "@/components/StatusLines";
import { chatOf, TextCard } from "@/components/TextCard";
import { Button } from "@/components/ui/button";
import { useViewChoice, ViewSwitcher } from "@/components/WidgetViews";
import { type MessageKey, t } from "@/i18n";
import { restartForProvider } from "@/layout/ProviderRestart";
import { holdCardPlace } from "@/lib/cardPlace";
import { useMinute } from "@/lib/minute";
import { contributionPath } from "@/lib/navigation";
import { openLink } from "@/lib/openLink";
import { appCallFor } from "@/lib/operationCalls";
import { requestOperation } from "@/lib/operationRun";
import { usePaneFocus } from "@/lib/paneFocus";
import { useFingerPane, usePreviewPane } from "@/lib/previewPane";
import { useFollows } from "@/lib/useFollows";
import { cn } from "@/lib/utils";
import { knownZone, zoneClock, zoneTime } from "@/lib/zoneTime";

export type Icon = NonNullable<SchemaStatusItem["icon"]>;
export type Effect = NonNullable<SchemaStatusItem["effect"]>;
type Tone = SchemaStatusItem["tone"];
type Live = NonNullable<SchemaStatusItem["live"]>;
type Widget = NonNullable<SchemaWidgetEntry["widget"]>;
type Slot = "footer" | "sidebar" | "header" | "today";

/** Every icon a contribution may name; the type makes the map complete, so a new server icon fails the build. */
export const ICONS: Record<Icon, LucideIcon> = {
  activity: Activity,
  "alarm-clock": AlarmClock,
  bell: Bell,
  bot: HeinzelFace,
  "briefcase-business": BriefcaseBusiness,
  calendar: Calendar,
  "calendar-clock": CalendarClock,
  "chart-line": ChartLine,
  "circle-alert": CircleAlert,
  "circle-check": CircleCheck,
  clock: Clock,
  cloud: Cloud,
  "cloud-drizzle": CloudDrizzle,
  "cloud-fog": CloudFog,
  "cloud-lightning": CloudLightning,
  "cloud-rain": CloudRain,
  "cloud-snow": CloudSnow,
  "cloud-sun": CloudSun,
  code: Code,
  "file-text": FileText,
  "git-pull-request": GitPullRequest,
  globe: Globe,
  heart: Heart,
  inbox: Inbox,
  info: Info,
  link: LinkIcon,
  "list-checks": ListChecks,
  mail: Mail,
  "message-square": MessageSquare,
  moon: Moon,
  "party-popper": PartyPopper,
  play: Play,
  rocket: Rocket,
  "ship-wheel": ShipWheel,
  star: Star,
  sun: Sun,
  terminal: Terminal,
  timer: Timer,
  users: Users,
  video: Video,
  wind: Wind,
  zap: Zap,
};

const TONE_TEXT: Record<Tone, string> = {
  neutral: "",
  ok: "text-ok",
  warn: "text-warn",
  bad: "text-bad",
};
const TONE_BORDER: Record<Tone, string> = {
  neutral: "border-l-border",
  ok: "border-l-ok",
  warn: "border-l-warn",
  bad: "border-l-bad",
};
const LIST = 300_000;
/** The lists themselves are asked again every five minutes: a new plugin's contribution shows without a reload. */

const fetchers = {
  status: (item?: string) =>
    unwrap(api.GET("/system/ui/status", { params: { query: item ? { item } : {} } })) as Promise<SchemaStatusEntry[]>,
  actions: (item?: string) =>
    unwrap(api.GET("/system/ui/actions", { params: { query: item ? { item } : {} } })) as Promise<SchemaActionEntry[]>,
  widgets: (item?: string) =>
    unwrap(api.GET("/system/ui/widgets", { params: { query: item ? { item } : {} } })) as Promise<SchemaWidgetEntry[]>,
};
type Kind = keyof typeof fetchers;
type ContributionEntries = SchemaStatusEntry[] | SchemaActionEntry[] | SchemaWidgetEntry[];
type EntryOf<K extends Kind> = Awaited<ReturnType<(typeof fetchers)[K]>>[number];

/** One kind's entries in `slot`, each kept current at its own refresh. */
function useEntries<K extends Kind>(kind: K, slot: Slot): { entries: EntryOf<K>[]; updatedAt: number } {
  const list = useQuery<ContributionEntries>({
    queryKey: ["ui", kind],
    queryFn: () => fetchers[kind](),
    refetchInterval: LIST,
    retry: false,
  });
  const entries = ((list.data ?? []) as EntryOf<K>[]).filter((entry) => entry.slots[slot]);
  return { entries, updatedAt: list.dataUpdatedAt };
}

/** One entry, asked again by id every `refresh` seconds; a failing request keeps what it showed. */
function useEntry<K extends Kind>(kind: K, entry: EntryOf<K>, updatedAt: number): EntryOf<K> {
  const query = useQuery({
    queryKey: ["ui", kind, entry.id],
    queryFn: async () => ((await fetchers[kind](entry.id))[0] ?? entry) as EntryOf<K>,
    initialData: entry,
    initialDataUpdatedAt: updatedAt,
    staleTime: entry.refresh * 1000,
    refetchInterval: entry.refresh * 1000,
    retry: false,
  });
  // The list's own copy only starts it off. Nothing here means that the server refused this browser since.
  return query.data ?? { ...entry, item: null, widget: null, views: null, badge: null };
}

export function useNow(every = 1000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const tick = window.setInterval(() => setNow(new Date()), every);
    return () => window.clearInterval(tick);
  }, [every]);
  return now;
}

const hhmm = (date: Date) => zoneTime(date);

/** A list row's value that ticks on its own (`ListEntry.live`): a zone's clock, a time, how soon. */
function ListLive({ live }: { live?: Live | null }) {
  const now = useNow(live?.kind === "clock" ? 1000 : 15_000);
  return live ? <span className="shrink-0 font-mono tabular-nums">{liveText(live, now)}</span> : null;
}

/** A live value in the person's locale: the time in a zone, a moment's time, or how soon it is. */
export function liveText(live: Live, now: Date): string {
  if (live.kind === "clock") {
    return zoneClock(now, live.zone);
  }
  const at = new Date(live.at);
  if (live.kind === "time") return hhmm(at);
  const minutes = Math.round((at.getTime() - now.getTime()) / 60_000);
  if (minutes < 1) return t("status.now");
  if (at.toDateString() !== now.toDateString()) return hhmm(at);
  if (minutes < 60) return t("status.inMinutes", { minutes });
  return t("status.inHours", { hours: Math.floor(minutes / 60), minutes: minutes % 60 });
}

/** Runs what a click does; a write first asks, showing the call the server built and its summary, never a label. */
export function useEffectRunner(): { run: (effect: Effect) => void; dialog: ReactNode } {
  const navigate = useNavigate();
  const location = useLocation();
  const queries = useQueryClient();
  const [outcome, setOutcome] = useState<string | null>(null);
  const [command, setCommand] = useState<string | null>(null);
  const call = async (operation: SchemaOperationCall) => {
    const url = new URL(`/api${operation.path}`, window.location.origin);
    const json = operation.body !== null && operation.body !== undefined;
    if (!json) for (const [key, value] of Object.entries(operation.query)) url.searchParams.set(key, String(value));
    const response = await fetch(
      new Request(url, {
        method: operation.method,
        headers: { Authorization: `Bearer ${token() ?? ""}`, ...(json ? { "Content-Type": "application/json" } : {}) },
        ...(json ? { body: JSON.stringify(operation.body) } : {}),
      }),
    );
    setOutcome(
      response.ok
        ? t("contrib.done", { command: operation.command })
        : problem(response.status, await response.json().catch(() => null)).message,
    );
    void queries.invalidateQueries({ queryKey: ["ui"] });
  };
  const run = (effect: Effect) => {
    setOutcome(null);
    if (effect.kind === "navigate") void navigate(contributionPath(effect.path, location));
    else if (effect.kind === "open") void openLink(effect.url);
    else if (effect.kind === "command") {
      const call = appCallFor(effect.command);
      if (call) requestOperation(call);
      else setCommand(effect.command);
    } else if (effect.call) {
      if (effect.call.read_only) void call(effect.call);
      else requestOperation(effect.call);
    }
  };
  const dialog = (
    <>
      <OperationDialog />
      {command && <CommandDialog command={command} onClose={() => setCommand(null)} />}
      <span className="sr-only" aria-live="polite">
        {outcome}
      </span>
    </>
  );
  return { run, dialog };
}

function IconOf({ icon, src, className }: { icon?: Icon | null; src?: string | null; className?: string }) {
  const Component = ownIcon(src, icon ? ICONS[icon] : undefined);
  if (!Component) return null;
  return <Component aria-hidden className={cn("size-3.5 shrink-0", className)} />;
}

/** The effect's button in a pane: it opens or runs what the item's click used to. */
function effectLabel(effect: Effect): string {
  return effect.kind === "open" || effect.kind === "navigate" ? t("status.open") : t("status.runIt");
}

/** Every bottom-row action carries an icon: an arrow for going somewhere, play for running something. */
function effectIcon(effect: Effect): LucideIcon {
  return effect.kind === "open" || effect.kind === "navigate" ? ArrowRight : Play;
}

/**
 * Whether an action destroys something (uninstall, remove, delete): drawn red and last, behind the operation's own
 * confirming dialog (design/README.md, "Actions"). The contribution contract has no flag for it yet.
 */
function destroys(effect: Effect): boolean {
  const operation = "operation" in effect ? String(effect.operation ?? "") : "";
  return /^(uninstall|remove|delete)\b/.test(operation);
}

/** A contribution's actions in the order of every row: as declared, destructive last. */
function ordered<T extends { effect: Effect }>(actions: readonly T[]): T[] {
  return [
    ...actions.filter((action) => !destroys(action.effect)),
    ...actions.filter((action) => destroys(action.effect)),
  ];
}

/** A footer status item: only its icon, in the colour and shape of its declared tone; text, detail and buttons in a pane. */
function FooterStatus({
  entry,
  updatedAt,
  run,
}: {
  entry: SchemaStatusEntry;
  updatedAt: number;
  run: (effect: Effect) => void;
}) {
  const current = useEntry("status", entry, updatedAt);
  const now = useNow(current.item?.live?.kind === "clock" ? 1000 : 30_000);
  const item = current.item;
  if (!item) {
    return current.problem ? <FooterItem label={current.problem} state="bad" icon={CircleAlert} /> : null;
  }
  const label = [item.text, item.live ? liveText(item.live, now) : ""].filter(Boolean).join(" ");
  const effect = item.effect;
  const actions = (
    <>
      {effect && (
        <PaneAction icon={effectIcon(effect)} leaves={effect.kind === "navigate"} onClick={() => run(effect)}>
          {effectLabel(effect)}
        </PaneAction>
      )}
      {ordered(item.actions ?? []).map((action) => (
        <PaneAction
          key={action.label}
          icon={action.icon ? ICONS[action.icon] : effectIcon(action.effect)}
          destructive={destroys(action.effect)}
          leaves={action.effect.kind === "navigate"}
          onClick={() => run(action.effect)}
        >
          {action.label}
        </PaneAction>
      ))}
    </>
  );
  const own = (
    <StatusLines
      lines={(item.detail ?? []).map(({ effect: press, live, icon, icon_src, ...line }) => ({
        ...line,
        icon: ownIcon(icon_src, icon ? ICONS[icon] : undefined),
        live: live ? liveText(live, now) : null,
        press: press ? () => run(press) : undefined,
        leaves: press?.kind === "navigate",
      }))}
    />
  );
  // The computer's readings swipe on to the person's other workspaces, where the app knows them.
  const lines =
    entry.id === MACHINE_ENTRY ? (
      <MachineGallery kind="status" title={item.text} current={own} remote={(other) => <RemoteLines entry={other} />} />
    ) : (
      own
    );
  const accessible = [
    label,
    ...(item.meters ?? []).map((meter) => `${meter.label}: ${meter.value == null ? "unavailable" : `${meter.value}%`}`),
  ].join("; ");
  // One frame for every plugin pane: the provider's lines (or its switch), then the frame's divider and one row with
  // the effect, the declared actions and the switch's own Share, Open or Retry.
  const pane = (body: ReactNode, row: ReactNode) => (
    <FooterItem
      label={accessible}
      // Meter labels already summarize detail bullets; keep the pane heading when there are no bullets.
      paneName={item.text || undefined}
      hideHeading={
        Boolean(item.meters?.length && item.detail?.length) || (item.presentation === "value" && Boolean(item.live))
      }
      about={item.about}
      state={stateOf(item.tone)}
      icon={
        (!item.presentation || item.presentation === "icon") && !item.meters?.length
          ? ownIcon(item.icon_src, item.icon ? ICONS[item.icon] : Info)
          : undefined
      }
      text={item.presentation === "value" && item.live ? liveText(item.live, now) : label}
      steady={Boolean(item.live)}
      content={
        item.meters?.length ? (
          <span aria-hidden className="flex h-4 items-end gap-px">
            {item.meters.map((meter) => (
              <span
                key={meter.label}
                className="flex h-4 w-1 items-end overflow-hidden rounded-sm bg-muted-foreground/15"
              >
                <span
                  className={cn("block w-full", DOT[meter.tone])}
                  style={{
                    height: `${meter.value == null ? 100 : Math.min(100, Math.max(8, meter.value))}%`,
                    opacity: meter.value == null ? 0.3 : 1,
                  }}
                />
              </span>
            ))}
          </span>
        ) : undefined
      }
      actions={row}
    >
      {body}
    </FooterItem>
  );
  // Under a switch the provider's first line is its status line when hz has none; the rest wait in Details, never bullets.
  if (item.toggle)
    return (
      <StatusControl
        entry={current}
        actions={actions}
        providerLines={item.detail?.map((line) => line.text)}
        frame={({ body, actions: row }) => pane(<div className="px-1.5">{body}</div>, row)}
      />
    );
  return pane(lines, actions);
}

function StatusControl({
  entry,
  actions,
  providerLines,
  frame,
}: {
  entry: SchemaStatusEntry;
  actions?: ReactNode;
  providerLines?: readonly string[];
  frame?: ComponentProps<typeof ContributionToggle>["frame"];
}) {
  const client = useQueryClient();
  const current = useEntry("status", entry, 0);
  const control = current.item?.toggle;
  if (!control) return null;
  return (
    <ContributionToggle
      control={control}
      actions={actions}
      providerLines={providerLines}
      frame={frame}
      refresh={async (signal) => {
        const entries = await unwrap(api.GET("/system/ui/status", { params: { query: { item: entry.id } }, signal }));
        const fresh = entries.find((candidate) => candidate.id === entry.id);
        if (fresh) {
          client.setQueryData(["ui", "status", entry.id], fresh);
          client.setQueryData<SchemaStatusEntry[]>(["ui", "status"], (previous) =>
            previous?.map((candidate) => (candidate.id === entry.id ? fresh : candidate)),
          );
        }
        return fresh?.item?.toggle ?? null;
      }}
      applySettings={async (expected, signal) => {
        const settings = Object.entries(expected).map(([name, value]) => {
          const split = name.lastIndexOf(".");
          if (split <= 0) throw new Error(t("contrib.toggle.unavailable"));
          return { section: name.slice(0, split), key: name.slice(split + 1), value };
        });
        await restartForProvider(control.label, settings, signal, () => client.invalidateQueries({ queryKey: ["ui"] }));
      }}
    />
  );
}

/** Operational switches are independent of placement preferences and remain available when the footer is hidden. */
export function ContributionControls({ module }: { module: string }) {
  const query = useQuery({ queryKey: ["ui", "status"], queryFn: () => fetchers.status(), retry: false });
  return (
    <>
      {(query.data ?? [])
        .filter((entry) => entry.module === module && entry.item?.toggle)
        .map((entry) => (
          <StatusControl key={entry.id} entry={entry} />
        ))}
    </>
  );
}

const DOT: Record<Tone, string> = {
  neutral: "bg-muted-foreground/40",
  ok: "bg-ok",
  warn: "bg-warn",
  bad: "bg-bad",
};

function StatusTicker({ item, run }: { item: NonNullable<SchemaStatusEntry["item"]>; run: (effect: Effect) => void }) {
  const now = useNow();
  const segments = item.segments ?? [];
  const lines = segments.map((line) =>
    [[line.text, line.live ? liveText(line.live, now) : ""].filter(Boolean).join(" "), line.secondary]
      .filter(Boolean)
      .join(" · "),
  );
  const label = `${item.text}: ${lines.join(" · ")}`;
  if (!lines.length) return null;
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={() => item.effect && run(item.effect)}
      className="hz-ticker mx-2 block min-w-0 rounded px-1 py-1 text-ui-sm text-muted-foreground tabular-nums hover:bg-accent/60 hover:text-foreground"
    >
      <span
        aria-hidden
        className="hz-ticker-track flex w-max font-mono"
        style={{ animationDuration: `${Math.max(30, lines.join("").length * 0.13)}s` }}
      >
        {[0, 1].map((copy) => (
          <span key={copy} className={copy ? "hz-ticker-copy flex gap-6 pr-6" : "flex gap-6 pr-6"}>
            {lines.map((line, index) => (
              <span key={segments[index]?.text}>{line}</span>
            ))}
          </span>
        ))}
      </span>
    </button>
  );
}

/** One sidebar status item: icon, text and live value; its detail and buttons on hover or focus; a click runs its effect. */
function SidebarStatusItem({
  entry,
  updatedAt,
  run,
  compact,
}: {
  entry: SchemaStatusEntry;
  updatedAt: number;
  run: (effect: Effect) => void;
  compact: boolean;
}) {
  const current = useEntry("status", entry, updatedAt);
  const now = useNow(current.item?.live?.kind === "clock" ? 1000 : 30_000);
  const detailId = useId();
  const whole = useRef<HTMLSpanElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const preview = usePreviewPane({ parts: [whole] });
  const { open } = preview;
  const finger = useFingerPane();
  // It stands right after its button and describes it, so the focus stays there.
  usePaneFocus({ open, pane: box, opener: whole, onClose: preview.close, into: "none" });
  const item = current.item;
  if (!item) {
    return current.problem ? (
      <span title={current.problem} className="shrink-0 text-muted-foreground/60">
        <CircleAlert aria-label={current.problem} className="size-3.5" />
      </span>
    ) : null;
  }
  if (item.presentation === "ticker") return <StatusTicker item={item} run={run} />;
  const label = [item.text, item.live ? liveText(item.live, now) : ""].filter(Boolean).join(" ");
  const detail = item.detail ?? [];
  const actions = item.actions ?? [];
  const more = detail.length > 0 || actions.length > 0 || Boolean(item.about);
  return (
    // Hover only previews what the focusable button shows
    <span ref={whole} className={cn("relative min-w-0", compact ? "block" : "shrink")} {...preview.area}>
      <button
        type="button"
        title={!more ? label : undefined}
        onClick={() => (item.effect ? run(item.effect) : preview.press())}
        {...preview.line}
        aria-expanded={more ? open : undefined}
        aria-describedby={more ? detailId : undefined}
        className={cn(
          "flex min-w-0 items-start gap-1.5 rounded px-1 hover:bg-accent/60",
          compact && "w-full py-1 text-left",
          TONE_TEXT[item.tone],
          !item.effect && !more && "cursor-default",
        )}
      >
        <IconOf icon={item.icon} src={item.icon_src} className="mt-[calc((1lh-0.875rem)/2)]" />
        <span className={cn("min-w-0 wrap-anywhere", item.live?.kind === "clock" && "font-mono tabular-nums")}>
          {label}
        </span>
      </button>
      {more && open && (
        <div
          ref={box}
          id={detailId}
          role="tooltip"
          data-pane-kept={preview.pinned ? "" : undefined}
          className={cn(
            "absolute z-(--layer-popover) w-72 rounded-xl border border-border bg-popover p-1.5 text-sm text-foreground shadow-xl",
            compact ? "bottom-full left-0 mb-2" : "right-0 bottom-full mb-2",
          )}
        >
          {(item.about || finger) && (
            <PaneTitle
              chrome={
                <>
                  {item.about && <AboutNumbers about={item.about} />}
                  {finger && (
                    <PaneAction ghost icon={X} onClick={preview.close}>
                      {t("pane.close")}
                    </PaneAction>
                  )}
                </>
              }
            >
              {item.text}
            </PaneTitle>
          )}
          <ul>
            {detail.map((line) => (
              <li key={line.text} className="flex items-center gap-2 rounded-lg px-2.5 py-1.5">
                <span
                  aria-hidden
                  className={cn(
                    "size-2 shrink-0 rounded-full",
                    line.tone === "ok"
                      ? "bg-ok"
                      : line.tone === "warn"
                        ? "bg-warn"
                        : line.tone === "bad"
                          ? "bg-bad"
                          : "bg-muted-foreground/40",
                  )}
                />
                <span className="min-w-0 flex-1" title={line.tooltip ?? undefined}>
                  {line.text}
                  {line.badge && (
                    <span className="ml-2 rounded-md border border-primary/40 px-2 py-0.5 text-xs text-foreground">
                      {line.badge}
                    </span>
                  )}
                  {line.secondary && <span className="block text-xs text-muted-foreground">{line.secondary}</span>}
                </span>
                <IconOf icon={line.icon} />
                {line.live && <span className="font-mono tabular-nums">{liveText(line.live, now)}</span>}
              </li>
            ))}
          </ul>
          <PaneLeave.Provider value={preview.close}>
            <PaneActions>
              {ordered(actions).map((action) => (
                <PaneAction
                  key={action.label}
                  icon={action.icon ? ICONS[action.icon] : effectIcon(action.effect)}
                  destructive={destroys(action.effect)}
                  leaves={action.effect.kind === "navigate"}
                  onClick={() => run(action.effect)}
                >
                  {action.label}
                </PaneAction>
              ))}
            </PaneActions>
          </PaneLeave.Provider>
        </div>
      )}
    </span>
  );
}

/** The built-in agenda keeps its specialized translated representation. */
export const NATIVE_FOOTER = ["org:meeting"];

/** Whether a contribution shows in a slot: the person's choice, its default, or `fallback` until the list loads. */
export function useShown(id: string, slot: Slot, fallback = true): boolean {
  const list = useQuery({
    queryKey: ["ui", "status"],
    queryFn: () => fetchers.status(),
    refetchInterval: LIST,
    retry: false,
  });
  const entry = list.data?.find((candidate) => candidate.id === id);
  return entry ? Boolean(entry.slots[slot]) : fallback;
}

/** Measure each contribution using its declared footer retention priority. */
function MeasuredStatus({
  entry,
  updatedAt,
  run,
}: {
  entry: SchemaStatusEntry;
  updatedAt: number;
  run: (effect: Effect) => void;
}) {
  const current = useEntry("status", entry, updatedAt);
  return (
    <FooterPart id={entry.id} label={current.item?.text} priority={current.item?.footer_priority ?? 40}>
      <FooterStatus entry={entry} updatedAt={updatedAt} run={run} />
    </FooterPart>
  );
}

/** The status items of a slot: in a row for the footer, stacked for the sidebar. */
export function StatusItems({
  slot,
  className,
  except = [],
  stacked = false,
  measured = false,
}: {
  slot: "footer" | "sidebar";
  className?: string;
  except?: string[];
  /** One under the other, as in the sidebar, for the footer's overflow. */
  stacked?: boolean;
  measured?: boolean;
}) {
  const all = useEntries("status", slot);
  const updatedAt = all.updatedAt;
  const entries = all.entries.filter((entry) => !except.includes(entry.id));
  const { run, dialog } = useEffectRunner();
  if (!entries.length) return null;
  const compact = slot === "sidebar" || stacked;
  return (
    <div
      className={cn(
        measured ? "contents" : compact ? "flex flex-col gap-0.5 px-2 text-ui-sm" : "flex min-w-0 items-center gap-3",
        className,
      )}
      data-slot={slot}
    >
      {entries.map((entry) =>
        compact ? (
          <SidebarStatusItem key={entry.id} entry={entry} updatedAt={updatedAt} run={run} compact />
        ) : measured ? (
          <MeasuredStatus key={entry.id} entry={entry} updatedAt={updatedAt} run={run} />
        ) : (
          <FooterStatus key={entry.id} entry={entry} updatedAt={updatedAt} run={run} />
        ),
      )}
      {dialog}
    </div>
  );
}

export function HeaderShortcut({
  icon,
  children,
  ...props
}: Omit<ComponentProps<typeof Button>, "variant" | "size" | "className"> & { icon: ReactNode }) {
  return (
    <Button
      type="button"
      variant="ghost"
      className="h-auto min-h-11 w-full justify-start gap-2.5 px-2.5 py-2 text-left text-sm whitespace-normal [&_svg]:shrink-0 [&_svg]:text-icon"
      {...props}
    >
      {icon}
      <span className="min-w-0 wrap-anywhere">{children}</span>
    </Button>
  );
}

function ActionButton({
  entry,
  updatedAt,
  run,
  onSelect,
}: {
  entry: SchemaActionEntry;
  updatedAt: number;
  run: (effect: Effect) => void;
  onSelect?: () => void;
}) {
  const current = useEntry("actions", entry, updatedAt);
  const Component = ownIcon(current.icon_src, ICONS[current.icon]);
  const badge = current.badge === 0 || current.badge == null ? null : String(current.badge);
  const effect = current.effect;
  const hint = badge ? t("action.badgeHint", { label: current.badge_label ?? current.label, badge }) : current.label;
  const hintId = `badge-hint-${entry.id}`;
  if (onSelect) {
    const badgeLabel = current.problem ?? (badge ? current.badge_label : null);
    const compactHintId = `${hintId}-compact`;
    return (
      <HeaderShortcut
        icon={<Component aria-hidden />}
        disabled={!effect}
        aria-label={badge ? `${current.label} (${badge})` : current.label}
        aria-describedby={badgeLabel ? compactHintId : undefined}
        title={badgeLabel ? undefined : hint}
        onClick={() => {
          if (!effect) return;
          onSelect();
          run(effect);
        }}
      >
        {current.label}
        {badge && (
          <span aria-hidden className="ml-2 rounded-full bg-primary px-1.5 text-xs text-primary-foreground">
            {badge}
          </span>
        )}
        {badgeLabel && (
          <span id={compactHintId} className="block text-xs text-muted-foreground">
            {badgeLabel}
          </span>
        )}
      </HeaderShortcut>
    );
  }
  return (
    <span className="group/badge relative inline-flex">
      <Button
        variant="ghost"
        size="icon"
        disabled={!effect}
        onClick={() => {
          if (!effect) return;
          run(effect);
        }}
        aria-label={badge ? `${current.label} (${badge})` : current.label}
        aria-describedby={badge ? hintId : undefined}
        title={badge ? undefined : (current.problem ?? current.label)}
        className="relative"
      >
        <Component aria-hidden />
        {badge && (
          <span
            aria-hidden
            className="absolute -top-0.5 -right-0.5 min-w-4 rounded-full bg-primary px-1 text-[10px] leading-4 text-primary-foreground"
          >
            {badge}
          </span>
        )}
      </Button>
      {badge && (
        <span
          id={hintId}
          role="tooltip"
          className="pointer-events-none absolute top-full right-0 z-50 mt-1 hidden w-max max-w-56 wrap-anywhere rounded-lg border bg-popover p-2.5 text-left text-xs text-popover-foreground shadow-md group-focus-within/badge:block group-hover/badge:block"
        >
          {hint}
        </span>
      )}
    </span>
  );
}

type HeaderMenu = {
  anchor: RefObject<HTMLElement | null>;
  open: boolean;
  onSelect: () => void;
  children: ReactNode;
};

/** Render header contributions as toolbar icons or labeled shortcuts. Keep effect dialogs mounted when the pane closes. */
export function HeaderActions({ menu }: { menu?: HeaderMenu } = {}) {
  const { entries, updatedAt } = useEntries("actions", "header");
  const { run, dialog } = useEffectRunner();
  const actions = entries.map((entry) => (
    <ActionButton key={entry.id} entry={entry} updatedAt={updatedAt} run={run} onSelect={menu?.onSelect} />
  ));
  if (menu) {
    return (
      <>
        {menu.open && (
          <AnchoredPopover
            anchor={menu.anchor}
            role="region"
            aria-label={t("top.more")}
            className="w-64"
            into="first"
            onClose={menu.onSelect}
          >
            {menu.children}
            {actions}
          </AnchoredPopover>
        )}
        {dialog}
      </>
    );
  }
  return entries.length ? (
    <>
      {actions}
      {dialog}
    </>
  ) : null;
}

/** The time now in `zone` as the app's own clock says; on another day than in `here`, its weekday before it. */
function clockNow(now: Date, zone: string, here?: string | null): string {
  const day = (of: string) => now.toLocaleDateString("en-GB", { weekday: "short", timeZone: of });
  return `${here && knownZone(here) && day(zone) !== day(here) ? `${day(zone)} ` : ""}${zoneTime(now, zone)}`;
}

/** A graphic's figure: a time ticks here (`clock_zone`), since the server's is as old as the last reading; in a
 *  zone this browser doesn't know, the server's stays. */
function Figure({ value, zone, here }: Readonly<{ value: string; zone?: string | null; here?: string | null }>) {
  return zone && knownZone(zone) ? <ClockFigure zone={zone} here={here} /> : value;
}
function ClockFigure({ zone, here }: Readonly<{ zone: string; here?: string | null }>) {
  return clockNow(useMinute(), zone, here);
}

/** What a card stands for: the whole text it carries (`CardWidget.whole`), else the widget itself. */
const drawn = (widget: Widget): Widget => (widget.kind === "card" && widget.whole ? widget.whole : widget);

/** What "Ask <Name>" writes about a card: a sentence that says whose words follow, never the module's own name. */
export function askText(title: string, said: string): string {
  if (said === title) return t("today.askTitle", { title });
  const text = said.startsWith(`${title}: `) ? said.slice(title.length + 2) : said;
  return t("today.askCard", { title, text });
}

/** The text of a widget, for "Ask <Name>" and the footer. */
export function widgetText(given: Widget): string {
  const widget = drawn(given);
  switch (widget.kind) {
    case "text":
      return `${widget.title}: ${widget.text}`;
    case "card":
      return widget.body ? `${widget.title}: ${widget.body}` : widget.title;
    case "list":
      return `${widget.title}: ${widget.items.map((item) => item.text).join("; ")}`;
    case "metric":
      return `${widget.label}: ${widget.value}${widget.delta ? ` (${widget.delta})` : ""}`;
    case "progress":
      return `${widget.label}: ${widget.done} of ${widget.total}`;
    case "chart":
      return `${widget.title}: ${widget.summary}`;
    case "graphic": {
      const now = new Date();
      const figure = (one: { value: string; clock_zone?: string | null }) =>
        one.clock_zone && knownZone(one.clock_zone) ? clockNow(now, one.clock_zone, widget.clock_zone) : one.value;
      const lines = [widget.caption, widget.detail].filter(Boolean).join("; ");
      const rows = (widget.rows ?? []).map(
        (row) =>
          `${row.label}: ${[row.icon_label, figure(row), row.detail && `(${row.detail})`, row.timeline && `[${row.timeline.summary}]`, row.spark && `[${row.spark.summary}]`].filter(Boolean).join(" ")}`,
      );
      const bars = widget.shares ? `. ${widget.shares.summary}` : "";
      return `${widget.label}: ${figure(widget)}${lines ? ` (${lines})` : ""}${rows.length ? `. ${rows.join("; ")}` : ""}${bars}`;
    }
  }
}

type GraphicData = Extract<Widget, { kind: "graphic" }>;

type TimelineData = NonNullable<NonNullable<GraphicData["rows"]>[number]["timeline"]>;
const DAY = 1440;
/** Each kind differs in height and fill, not only in colour: work is a full solid bar, free time a half one, night a
 *  low striped band. */
const STRETCH: Record<TimelineData["segments"][number]["kind"], string> = {
  work: "h-full bg-primary",
  off: "h-1/2 bg-muted-foreground/70",
  night: "h-1/3 bg-[repeating-linear-gradient(135deg,var(--color-muted-foreground)_0_2px,transparent_2px_4px)]",
};

/** The mark of now on a strip. */
function NowMark({ minute }: Readonly<{ minute: number }>) {
  return (
    <span
      data-now=""
      className="absolute -top-0.5 -bottom-0.5 w-0.5 -translate-x-1/2 rounded-full bg-foreground"
      style={{ left: `${(minute / DAY) * 100}%` }}
    />
  );
}
function ClockMark({ zone }: Readonly<{ zone: string }>) {
  const [hours = 0, minutes = 0] = zoneTime(useMinute(), zone).split(":").map(Number);
  return <NowMark minute={hours * 60 + minutes} />;
}

/** A thin 24-hour strip of one local day with where now is, there (`here`) by the app's own clock; the summary is its
 *  text alternative. */
function TimelineStrip({ timeline, here }: Readonly<{ timeline: TimelineData; here?: string | null }>) {
  const at = (minute: number) => `${(minute / DAY) * 100}%`;
  return (
    <span
      role="img"
      aria-label={timeline.summary}
      title={timeline.summary}
      data-timeline=""
      className="relative mt-1 block h-2.5 w-full"
    >
      <span className="absolute inset-0 overflow-hidden rounded-sm border border-border bg-muted">
        {timeline.segments.map((segment) => (
          <span
            key={segment.start_minute}
            data-kind={segment.kind}
            className={cn("absolute bottom-0", STRETCH[segment.kind])}
            style={{ left: at(segment.start_minute), width: at(segment.end_minute - segment.start_minute) }}
          />
        ))}
      </span>
      {timeline.now_minute != null &&
        (here && knownZone(here) ? <ClockMark zone={here} /> : <NowMark minute={timeline.now_minute} />)}
    </span>
  );
}

type RowData = NonNullable<GraphicData["rows"]>[number];

/** One compact entry. Stacked, its text is one line and its strip or sparkline spans the card below it. */
function GraphicEntry({ row, stacked, here }: Readonly<{ row: RowData; stacked: boolean; here?: string | null }>) {
  const name = (
    <span
      className={cn("flex items-center gap-1 text-xs text-muted-foreground", stacked ? "min-w-0 flex-1" : "mb-auto")}
    >
      <span className={stacked ? "truncate" : "min-w-0 wrap-anywhere"}>{row.label}</span>
      <IconOf icon={row.icon} className="size-4" />
      {row.icon_label && <span className="sr-only">{row.icon_label}</span>}
    </span>
  );
  const figures = (
    <>
      <span
        className={cn(
          "font-medium tabular-nums",
          row.spark && !stacked ? "text-2xl font-semibold" : "text-sm",
          TONE_TEXT[row.tone ?? "neutral"],
        )}
      >
        <Figure value={row.value} zone={row.clock_zone} here={here} />
      </span>
      {row.detail && <span className="text-xs text-muted-foreground tabular-nums">{row.detail}</span>}
    </>
  );
  return (
    <li title={row.hint ?? undefined} className="relative flex min-w-0 flex-col gap-0.5">
      {stacked ? (
        <span data-row-text="" className="flex min-w-0 items-baseline gap-2 whitespace-nowrap">
          {name}
          {figures}
        </span>
      ) : (
        <>
          {name}
          {figures}
        </>
      )}
      {row.hint && <span className="sr-only">{row.hint}</span>}
      {row.timeline && <TimelineStrip timeline={row.timeline} here={here} />}
      {row.spark && <Sparkline spark={row.spark} />}
    </li>
  );
}

/** The compact entries under a graphic, e.g. the next days: side by side while they fit, wrapping on a phone, or
 *  stacked so every row's strip starts and ends at the same edges. */
function GraphicRows({
  rows,
  layout,
  here,
}: Readonly<{ rows: RowData[]; layout: GraphicData["row_layout"]; here?: string | null }>) {
  if (!rows.length) return null;
  const stacked = layout === "stacked";
  const columns = rows.some((row) => row.spark)
    ? "grid-cols-1 @[11rem]/graphic:grid-cols-2"
    : "grid-cols-[repeat(auto-fit,minmax(5rem,1fr))]";
  return (
    <ul
      data-graphic-rows={stacked ? "stacked" : "columns"}
      className={cn("grid gap-x-3 pt-2", stacked ? "grid-cols-1 gap-y-3" : cn("gap-y-2", columns))}
    >
      {rows.map((row) => (
        <GraphicEntry key={row.label} row={row} stacked={stacked} here={here} />
      ))}
    </ul>
  );
}

const machineStatusKey = hashKey(["ui", "status", MACHINE_ENTRY]);

/** The local machine's Today card shares the reading already refreshed by its footer meter. */
function MachineWidgetBody({ widget, run }: { widget: Widget; run: (effect: Effect) => void }) {
  const cache = useQueryClient().getQueryCache();
  const cpu = useSyncExternalStore(cache.subscribe, () => {
    const status = cache.get<SchemaStatusEntry>(machineStatusKey);
    // When the footer is hidden, the widget keeps its own reading and refresh cadence.
    return status?.isActive() ? status.state.data?.item?.meters?.find((meter) => meter.label === "CPU") : undefined;
  });
  if (widget.kind === "graphic" && cpu) {
    return (
      <WidgetBody
        widget={{ ...widget, value: `CPU ${cpu.value == null ? "Unavailable" : `${cpu.value}%`}` }}
        run={run}
      />
    );
  }
  return <WidgetBody widget={widget} run={run} />;
}

/** What a card shows, by its shape; `run` does what a press in it means. */
export function WidgetBody({
  widget: given,
  jobReport = false,
  active = true,
  run,
}: {
  widget: Widget;
  jobReport?: boolean;
  /** False while another view of its card shows. */
  active?: boolean;
  run: (effect: Effect) => void;
}) {
  const widget = drawn(given);
  switch (widget.kind) {
    case "text":
      return (
        <TextCard
          widget={widget}
          jobReport={jobReport}
          active={active}
          onOpen={() => {
            const chat = chatOf(widget);
            if (chat) run(chat.effect);
          }}
        />
      );
    case "card":
      return (
        <>
          <AboutHead about={widget.about}>
            <h3 data-widget-head="" className="flex items-center gap-2 font-semibold [overflow-wrap:anywhere]">
              <IconOf icon={widget.icon} />
              {widget.title}
            </h3>
          </AboutHead>
          {widget.body && (
            <p className="text-xs whitespace-pre-line text-muted-foreground [overflow-wrap:anywhere]">{widget.body}</p>
          )}
        </>
      );
    case "list":
      return (
        <>
          <AboutHead about={widget.about}>
            <h3 data-widget-head="" className="font-semibold">
              {widget.title}
            </h3>
          </AboutHead>
          <ul className="-mx-1 mt-2 flex flex-col gap-1 text-xs">
            {widget.items.map((item, place) => {
              const effect = item.effect;
              const text = (
                <>
                  <span className={cn("flex justify-between gap-2", TONE_TEXT[item.tone])}>
                    <span className="min-w-0 wrap-anywhere">{item.text}</span>
                    <ListLive live={(item as { live?: Live | null }).live} />
                  </span>
                  {item.detail && <span className="block wrap-anywhere text-muted-foreground">{item.detail}</span>}
                </>
              );
              return (
                // biome-ignore lint/suspicious/noArrayIndexKey: two items may have the same words, and nothing else to tell them apart
                <li key={`${place}:${item.text}`}>
                  {effect ? (
                    <button
                      type="button"
                      onClick={() => run(effect)}
                      className="w-full rounded px-1 text-left hover:bg-accent/60"
                    >
                      {text}
                    </button>
                  ) : (
                    <div className="px-1">{text}</div>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      );
    case "metric":
      return (
        <>
          <AboutHead about={widget.about}>
            <h3 data-widget-head="" className="text-xs text-muted-foreground">
              {widget.label}
            </h3>
          </AboutHead>
          <p className={cn("text-2xl font-semibold tabular-nums", TONE_TEXT[widget.tone])}>{widget.value}</p>
          {widget.delta && <p className="text-xs text-muted-foreground">{widget.delta}</p>}
        </>
      );
    case "progress":
      return (
        <>
          <AboutHead about={widget.about} clear>
            <h3 data-widget-head="" className="text-xs text-muted-foreground">
              {widget.label}
            </h3>
          </AboutHead>
          <Progress label={widget.label} value={widget.done} max={widget.total} />
          <p className="text-xs tabular-nums">{t("contrib.progress", { done: widget.done, total: widget.total })}</p>
        </>
      );
    case "chart":
      return <ChartBody widget={widget} />;
    case "graphic": {
      // Data only: a big value beside an icon or a Heinzelmännchen dressed by the closed list of accessories.
      // Without an illustration only the label shares a line with Open and Hide. Leave the rest full-width.
      const illustrated = Boolean(widget.avatar || widget.icon);
      // A third button there would leave a phone's text a narrow strip: with the sign, too, only the label makes room.
      const wholeHead = illustrated && !widget.about;
      return (
        <div className="@container/graphic flex flex-col gap-3">
          <div
            data-widget-head={wholeHead ? "" : undefined}
            data-about={widget.about ? "" : undefined}
            className={cn("flex items-center gap-4", widget.about && CARD_HEAD)}
          >
            {widget.avatar ? (
              <HeinzelAvatar
                view="full"
                label={t("contrib.graphic.heinzel")}
                accessories={widget.avatar.accessories ?? []}
                className="h-28 w-auto max-w-32"
              />
            ) : (
              widget.icon && <IconOf icon={widget.icon} className="size-10 text-muted-foreground" />
            )}
            <div className="min-w-0 flex-1 wrap-anywhere">
              <h3
                data-widget-head={wholeHead ? undefined : ""}
                className={cn(
                  "text-xs text-muted-foreground",
                  !illustrated && "flex min-h-[calc(var(--widget-action-size,2rem)-0.25rem)] items-center",
                )}
              >
                {widget.label}
              </h3>
              <AboutNumbers about={widget.about} className={CARD_SIGN} />
              <p
                className={cn("text-2xl font-semibold tabular-nums @[15rem]/graphic:text-3xl", TONE_TEXT[widget.tone])}
              >
                <Figure value={widget.value} zone={widget.clock_zone} />
              </p>
              {widget.caption && <p className="text-sm text-pretty text-muted-foreground">{widget.caption}</p>}
              {widget.detail && <p className="text-xs text-muted-foreground">{widget.detail}</p>}
            </div>
          </div>
          <GraphicRows rows={widget.rows ?? []} layout={widget.row_layout} here={widget.clock_zone} />
          {widget.shares && <ShareBar shares={widget.shares} />}
        </div>
      );
    }
  }
}

const toneOf = (value: unknown): Tone => (value === "ok" || value === "warn" || value === "bad" ? value : "neutral");
const textOf = (value: unknown): string => (typeof value === "string" ? value.slice(0, 160) : "");

/** Another workspace's status detail: its words and tones only. Nothing it sends can run here. */
function RemoteLines({ entry }: { entry: RemoteEntry }) {
  const lines = Array.isArray(entry.item?.detail) ? entry.item.detail : [];
  if (!lines.length) return <MachineNote state="unsupported" inset />;
  return (
    <StatusLines lines={lines.slice(0, 12).map((line) => ({ text: textOf(line?.text), tone: toneOf(line?.tone) }))} />
  );
}

/** Another workspace's Today card, rebuilt from the values it may show; no buttons, links or effects. */
function RemoteCard({ entry }: { entry: RemoteEntry }) {
  const widget = entry.widget;
  if (widget?.kind !== "graphic") return <MachineNote state="unsupported" />;
  const rows = Array.isArray(widget.rows) ? widget.rows : [];
  return (
    <WidgetBody
      run={() => {}}
      widget={{
        kind: "graphic",
        label: textOf(widget.label),
        value: textOf(widget.value),
        caption: textOf(widget.caption) || undefined,
        detail: textOf(widget.detail) || undefined,
        tone: toneOf(widget.tone),
        row_layout: "columns",
        rows: rows.slice(0, 6).map((row) => ({
          label: textOf(row?.label),
          value: textOf(row?.value),
          detail: textOf(row?.detail) || undefined,
          tone: toneOf(row?.tone),
        })),
      }}
    />
  );
}

/** How much of the Today grid a widget takes: what it asks for, else what its kind needs. The spans widen with the
 *  grid's own width (container queries), so beside the chat a wide widget never claims a column that isn't there. */
export const SIZES = {
  small: "",
  medium: "@[31rem]:col-span-2",
  wide: "@[31rem]:col-span-2 @4xl:col-span-3",
} as const;
const DEFAULT_SIZE: Record<Widget["kind"], keyof typeof SIZES> = {
  metric: "small",
  progress: "small",
  card: "small",
  text: "medium",
  list: "small",
  graphic: "medium",
  chart: "medium",
};
export const sizeOf = (widget: Widget): keyof typeof SIZES => widget.size ?? DEFAULT_SIZE[drawn(widget).kind];

/** The page a card opens: the view showing names its own, else the card's (`WidgetLet.detail`); none, no button. */
export function detailOf(entry: SchemaWidgetEntry, index: number): Effect | null {
  return entry.views?.[index]?.detail ?? entry.detail ?? null;
}

/** A card's head line ends before the buttons in the corner, and before the sign that says where its numbers are from. */
const HEAD_ROOM = "[&_[data-widget-head]]:pr-[calc(var(--widget-chrome,0rem)+var(--about-room,0rem))]";

function WidgetCard({
  entry,
  updatedAt,
  run,
  ask: askDefault,
  onHide,
}: {
  entry: SchemaWidgetEntry;
  updatedAt: number;
  run: (effect: Effect) => void;
  ask?: AskHeinzel | null;
  /** Settled once it is off Today; refused, it rejects, and the card stays. */
  onHide: (id: string, title: string) => Promise<void>;
}) {
  const current = useEntry("widgets", entry, updatedAt);
  // `title` is set below, before anything can be pulled.
  const follows = useFollows(() => onHide(current.id, title));
  const choice = useViewChoice(current);
  const widget = current.widget;
  if (!widget) return null;
  const jobReport = current.id === "heinzel:job-reports";
  // The card is named and sized by its first view; its colour, buttons and "Ask" follow the view showing.
  const views = current.views ?? [];
  const shown = drawn(views[choice.index]?.widget ?? widget);
  const tone = "tone" in shown ? shown.tone : "neutral";
  // Several reports in one card are no report of the first one alone.
  const reports = views.length > 1 && views.every((view) => drawn(view.widget).kind === "text");
  const title = reports ? t("contrib.text.reports") : "title" in widget ? widget.title : widget.label;
  const cardActions = shown.kind === "card" || shown.kind === "text" ? (shown.actions ?? []) : [];
  // The page with the whole story: the chat of the Heinzel that wrote it, else the showing view's own, else the
  // card's; none, no Open button (detailOf).
  const chat = shown.kind === "text" ? chatOf(shown) : null;
  const detail = chat?.effect ?? detailOf(current, choice.index);
  // The Heinzel that wrote it has it in its own chat, one press away; its report is not copied to another one.
  const ask = chat ? null : askDefault;
  return (
    <li
      ref={follows}
      className={cn(
        // Only the head line leaves room for the buttons in the corner; the rest of the card uses its full width.
        "group/card relative flex min-w-0 flex-col gap-2 rounded-lg border-l-4 bg-card p-3 text-sm shadow-sm",
        // Match PaneChrome even when a narrow browser reports a fine pointer (see index.css).
        detail
          ? "[--about-right:calc(2*var(--widget-action-size,2rem)+0.375rem)] [--widget-chrome:calc(2*var(--widget-action-size,2rem)+0.5rem)]"
          : "[--about-right:var(--widget-action-size,2rem)] [--widget-chrome:calc(var(--widget-action-size,2rem)+0.25rem)]",
        HEAD_ROOM,
        TONE_BORDER[tone],
        SIZES[sizeOf(widget)],
      )}
      data-widget={current.id}
      data-size={sizeOf(widget)}
    >
      <PaneChrome>
        {detail && (
          // Every card that has a page opens it from here, the same corner on every card, left of Hide.
          <PaneAction ghost icon={ArrowUpRight} data-widget-open="" onClick={() => run(detail)}>
            {chat?.label ?? t("today.openDetail", { title })}
          </PaneAction>
        )}
        <PaneAction ghost icon={X} onClick={() => void onHide(current.id, title).catch(() => {})}>
          {t("today.hide", { title })}
        </PaneAction>
      </PaneChrome>
      {views.length > 1 ? (
        <ViewSwitcher title={title} views={views} index={choice.index} choose={choice.choose}>
          {(view, active) => <WidgetBody widget={view} jobReport={jobReport} active={active} run={run} />}
        </ViewSwitcher>
      ) : current.id === MACHINE_ENTRY ? (
        <MachineGallery
          kind="widgets"
          title={title}
          current={<MachineWidgetBody widget={shown} run={run} />}
          remote={(other) => <RemoteCard entry={other} />}
        />
      ) : (
        <div className="min-w-0">
          <WidgetBody widget={shown} jobReport={jobReport} run={run} />
        </div>
      )}
      {(cardActions.length > 0 || ask) && (
        <PaneActions className="mt-auto" words={shown.kind === "text" ? "fit" : "lead"}>
          {ordered(cardActions).map((action) => (
            <PaneAction
              key={action.label}
              icon={action.icon ? ICONS[action.icon] : effectIcon(action.effect)}
              destructive={destroys(action.effect)}
              onClick={() => run(action.effect)}
            >
              {action.label}
            </PaneAction>
          ))}
          {ask && (
            <PaneAction
              key="ask"
              icon={MessageSquare}
              onClick={() => ask.ask(askText(title, widgetText(shown)) + aboutText(shown.about))}
            >
              {t("today.askHeinzel", { name: ask.name })}
            </PaneAction>
          )}
        </PaneActions>
      )}
    </li>
  );
}

/** The Today widgets modules add, as cards in the Today grid; "Ask <Name>" frames the text as the module's. */
export function TodayWidgets({ ask }: { ask?: AskHeinzel | null }) {
  const { entries, updatedAt } = useEntries("widgets", "today");
  const { run, dialog } = useEffectRunner();
  const { hide, restore } = useWidgetVisibility();
  const [undo, setUndo] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const onHide = (id: string, title: string) => {
    setRefused(null);
    holdCardPlace();
    return hide(id).then(
      () => setUndo(id),
      (error: unknown) => {
        setUndo(null);
        setRefused(title);
        throw error;
      },
    );
  };
  // One card per contribution id, whatever the list repeats.
  const unique = [...new Map(entries.map((entry) => [entry.id, entry])).values()];
  if (!unique.length && !undo && !refused) return null;
  return (
    <>
      {unique.map((entry) => (
        <WidgetCard key={entry.id} entry={entry} updatedAt={updatedAt} run={run} ask={ask} onHide={onHide} />
      ))}
      {/* The confirmation and its live region are not list items: they go beside the grid, not in it. */}
      {createPortal(dialog, document.body)}
      {undo &&
        createPortal(
          <HideToast
            onUndo={() => {
              void restore([undo]);
              setUndo(null);
            }}
            onDone={() => setUndo(null)}
          />,
          document.body,
        )}
      {refused && createPortal(<HideFailed title={refused} onDone={() => setRefused(null)} />, document.body)}
    </>
  );
}

const SLOT_LABEL = {
  footer: "contrib.slot.footer",
  sidebar: "contrib.slot.sidebar",
  header: "contrib.slot.header",
  today: "contrib.slot.today",
} as const;

/** Where each placement is, in words people use, and a line saying what it looks like there. */
const PLACE: Record<Slot, { title: MessageKey; help: MessageKey }> = {
  footer: { title: "contrib.place.footer", help: "contrib.place.footer.help" },
  sidebar: { title: "contrib.place.sidebar", help: "contrib.place.sidebar.help" },
  header: { title: "contrib.place.header", help: "contrib.place.header.help" },
  today: { title: "contrib.place.today", help: "contrib.place.today.help" },
};
const KIND_OF = { status: "status", action: "actions", widget: "widgets" } as const;

/** A small live look at a contribution as it appears in one placement; decoration, the row's text says it all. */
function PlacementPreview({ info, slot, on }: { info: SchemaContributionInfo; slot: Slot; on: boolean }) {
  const key = KIND_OF[info.kind as keyof typeof KIND_OF];
  const now = useNow(1000);
  const entry = useQuery<SchemaStatusEntry | SchemaActionEntry | SchemaWidgetEntry | null>({
    queryKey: ["ui", key, info.id],
    queryFn: async () => (await fetchers[key](info.id))[0] ?? null,
    enabled: Boolean(key),
    retry: false,
  });
  const found = entry.data as (SchemaStatusEntry & SchemaActionEntry & SchemaWidgetEntry) | null | undefined;
  let body: ReactNode = <span className="truncate">{info.title}</span>;
  if (info.kind === "status" && found?.item) {
    const live = found.item.live ? ` ${liveText(found.item.live, now)}` : "";
    body = (
      <>
        <IconOf icon={found.item.icon} src={found.item.icon_src} />
        <span className="truncate font-mono tabular-nums">{`${found.item.text}${live}`}</span>
      </>
    );
  } else if (info.kind === "action" && found) {
    body = (
      <>
        <IconOf icon={found.icon} src={found.icon_src} className="size-4" />
        <span className="truncate">{found.label}</span>
      </>
    );
  } else if (info.kind === "widget" && found?.widget) {
    body = <span className="truncate">{widgetText(found.widget)}</span>;
  }
  return (
    <span
      aria-hidden
      data-preview={slot}
      className={cn(
        "flex h-9 w-44 shrink-0 items-center gap-1.5 overflow-hidden rounded-md border border-border bg-card px-2 text-ui-sm text-muted-foreground",
        slot === "footer" && "border-t-2",
        slot === "today" && "border-l-4",
        !on && "opacity-40",
      )}
    >
      {body}
    </span>
  );
}

/** "In the footer", "In the sidebar", … for every contribution of `module`: what it is, a live preview of how it
 *  looks there, and a switch (`hz system ui show|hide`). The same row for every "show in …" setting. */
export function ContributionToggles({ module }: { module: string }) {
  const queries = useQueryClient();
  const list = useQuery({
    queryKey: ["ui", "list"],
    queryFn: () => unwrap(api.GET("/system/ui/list")),
    retry: false,
  });
  const [busy, setBusy] = useState<string | null>(null);
  const mine = (list.data ?? []).filter((info) => info.module === module);
  if (!mine.length) return null;
  const toggle = async (id: string, slot: string, shown: boolean) => {
    setBusy(`${id}:${slot}`);
    try {
      const path = shown ? "/system/ui/show" : "/system/ui/hide";
      await unwrap(api.POST(path, { params: { query: { item: id, slot } } }));
      await queries.invalidateQueries({ queryKey: ["ui"] });
    } finally {
      setBusy(null);
    }
  };
  return (
    <section aria-label={t("contrib.title")} className="mt-6">
      <h4 className="mb-1 text-ui font-medium">{t("contrib.title")}</h4>
      <ul>
        {mine.flatMap((info) =>
          Object.entries(info.slots).map(([slot, on]) => {
            const place = PLACE[slot as Slot];
            const label = `${t(SLOT_LABEL[slot as Slot])}: ${info.title}`;
            return (
              <li
                key={`${info.id}:${slot}`}
                className="flex items-center gap-4 border-b border-border/70 py-3 text-ui last:border-b-0"
              >
                <span className="min-w-0 flex-1">
                  <span className="block">{t(place.title)}</span>
                  <span className="block text-sm text-muted-foreground">{t(place.help, { title: info.title })}</span>
                </span>
                <PlacementPreview info={info} slot={slot as Slot} on={on} />
                <button
                  type="button"
                  role="switch"
                  aria-checked={on}
                  aria-label={label}
                  disabled={busy === `${info.id}:${slot}`}
                  onClick={() => void toggle(info.id, slot, !on)}
                  className={cn(
                    "relative h-4 w-7 shrink-0 rounded-full transition-colors disabled:opacity-50",
                    on ? "bg-switch" : "bg-accent",
                  )}
                >
                  <span
                    className={cn(
                      "absolute top-0.5 left-0.5 size-3 rounded-full bg-white transition-transform",
                      on && "translate-x-3",
                    )}
                  />
                </button>
              </li>
            );
          }),
        )}
      </ul>
    </section>
  );
}

/** A widget that declares a place in the menu bar window (`menu_bar`, design v3 5.4). */
export type MenuBarWidget = SchemaWidgetEntry & {
  menu_bar?: "small" | "medium" | "wide" | null;
  title?: string | null;
};

/** Every widget that declares `menu_bar`, in the order the workspace gives; `updatedAt` is the list's read time. */
/** How long the widget list may take before the menu bar says so instead of waiting (owner report of 2026-12-08). */
export const WIDGETS_TIMEOUT = 20_000;

/** The widget list, or an error once it took longer than `WIDGETS_TIMEOUT`. */
function widgetsInTime(): Promise<ContributionEntries> {
  return new Promise((resolve, reject) => {
    const timer = window.setTimeout(() => reject(new Error(t("calendar.widgetsLate"))), WIDGETS_TIMEOUT);
    fetchers.widgets().then(
      (entries) => {
        window.clearTimeout(timer);
        resolve(entries);
      },
      (error: unknown) => {
        window.clearTimeout(timer);
        reject(error);
      },
    );
  });
}

export function useMenuBarWidgets(): {
  entries: MenuBarWidget[];
  updatedAt: number;
  /** pending until the first answer; error with `error` when the list could not be read (or was late). */
  status: "pending" | "error" | "success";
  error: string | null;
} {
  const list = useQuery<ContributionEntries>({
    queryKey: keys.ui.widgets,
    queryFn: widgetsInTime,
    refetchInterval: LIST,
    retry: false,
  });
  const all = (list.data ?? []) as MenuBarWidget[];
  return {
    entries: all.filter((entry) => Boolean(entry.menu_bar)),
    updatedAt: list.dataUpdatedAt,
    status: list.data ? "success" : list.status,
    error: list.error ? list.error.message || String(list.error) : null,
  };
}

/** One menu bar widget's body, asked again at its own refresh, with its view switcher and buttons as on Today. */
export function MenuBarWidgetBody({ entry, updatedAt }: { entry: MenuBarWidget; updatedAt: number }) {
  const current = useEntry("widgets", entry, updatedAt) as MenuBarWidget;
  const choice = useViewChoice(current);
  const { run, dialog } = useEffectRunner();
  const widget = current.widget;
  if (!widget) return null;
  const views = current.views ?? [];
  const shown = views[choice.index]?.widget ?? widget;
  const title = "title" in widget ? widget.title : widget.label;
  return (
    <div className={cn("min-w-0 space-y-2 text-sm", HEAD_ROOM)}>
      {views.length > 1 ? (
        <ViewSwitcher title={title} views={views} index={choice.index} choose={choice.choose}>
          {(view) => <WidgetBody widget={view} run={run} />}
        </ViewSwitcher>
      ) : (
        <WidgetBody widget={shown} run={run} />
      )}
      {createPortal(dialog, document.body)}
    </div>
  );
}
