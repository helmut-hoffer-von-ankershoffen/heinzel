// What the Updates pane says, decided in one place: ONE headline for the overall state (`kind`), then who acts next,
// then one plain line per thing that differs (each plugin), and one "Last checked" time that says what it covers.
// Pure, so every state is tested without rendering. Green ("ok") is claimed only when a fresh check confirmed Heinzel
// and every plugin; anything unknown stays neutral, never green. A release a newer one replaced is never named.

import type { State } from "@/components/FooterItem";
import type { ProgressSegment } from "@/components/Progress";
import { t } from "@/i18n";
import type { AutoUpdateStatus, PluginHold } from "./autoUpdateApi";
import type { UpdateStatus } from "./controller";

/** A check older than this (four of the server's thirty-minute rounds) no longer confirms anything. */
export const FRESH_MS = 2 * 60 * 60 * 1000;

export type Row = {
  id: string;
  tone: State;
  text: string;
  detail?: string;
  /** A spinner instead of a dot: something is being asked or installed right now. */
  busy?: boolean;
  alert?: boolean;
  /** The plugin whose version pin a person may lift from this row. */
  unpin?: string;
  /** A plugin the person keeps as installed: the line offers to let it update again. */
  keep?: string;
  /** A plugin installed from a checkout or folder: the line offers an Update button, or says why it can't. */
  refresh?: string;
  /** The row offers the update log (a failed automatic update). */
  logs?: boolean;
};

/** How a check the person asked for ended: it looked, only partly got answers, or the server did not look again. */
export type Checked = "done" | "partial" | "skipped";

export type Inputs = {
  status: UpdateStatus | undefined;
  /** The release-status request failed, as opposed to not having answered yet. */
  statusFailed: boolean;
  plan: AutoUpdateStatus | undefined;
  planFailed: boolean;
  now: Date;
  /** The installer's own words while it runs, and its last answer. */
  phase: string | null;
  message: string | null;
  problem: string | null;
  /** The check the person just asked for, until it is old news. */
  checked?: Checked | null;
  /** hz follows the edge channel: automatic updates never move hz itself there, a person does. */
  edge?: boolean;
};

/** The overall state the headline names; exactly one holds. */
export type Kind =
  | "updating"
  | "failed"
  | "restart"
  | "auto-failed"
  | "ready"
  | "manual"
  | "waiting"
  | "current"
  | "core-current"
  | "desktop"
  | "unknown"
  | "checking"
  | "off";

export type View = {
  kind: Kind;
  /** The one headline: the pane's title and the footer icon's name. */
  headline: string;
  /** When Heinzel and the plugins were last looked at, and what that time covers; null when nothing answered yet. */
  lastChecked: string | null;
  /** The plain facts behind the headline, for the details: installed, newest release, each check's time. */
  facts: string[];
  /** The footer icon's state. */
  tone: State;
  /** Whether anything can be installed now or installs by itself, for the footer icon's pulse. */
  available: boolean;
  rows: Row[];
  /** Everything that installs by itself or that a person can install now: Heinzel itself and each plugin. */
  count: number;
  /** Whether the pane can offer to look again. */
  canRetry: boolean;
  /** True only when a fresh check confirmed Heinzel and all its plugins. */
  allCurrent: boolean;
  /** The parts an update would change: Heinzel itself first, then each plugin. */
  parts: Part[];
};

export type Part = { id: string; label: string };

/** The parts as segments when the server applies on its own and reports no steps: all running, never a percentage. */
export function partSegments(parts: Part[]): ProgressSegment[] {
  return parts.map((part) => ({ ...part, state: "running" as const }));
}

const parse = (value: string | null | undefined): Date | null => {
  const date = value ? new Date(value) : null;
  return date && !Number.isNaN(date.getTime()) ? date : null;
};

/** "10:32" today, "Nov 6, 10:32" on another day. */
export function whenText(date: Date, now: Date): string {
  const time = date.toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  if (date.toDateString() === now.toDateString()) return time;
  return `${date.toLocaleDateString("en", { month: "short", day: "numeric" })}, ${time}`;
}

/** The pane's first line after "Check for updates". */
function checkedText(checked: Checked, plan: AutoUpdateStatus | undefined, now: Date): string {
  if (checked !== "skipped") return t(checked === "done" ? "updates.checkedNow" : "updates.checkedPartly");
  const last = parse(plan?.checked_at);
  return last ? t("updates.checkSkipped", { when: whenText(last, now) }) : t("updates.checkNotRun");
}

const wherePhrase = (hold: PluginHold): string =>
  t(hold.how === "folder" ? "updates.fromFolder" : hold.how === "link" ? "updates.fromLink" : "updates.fromGit");

function holdText(hold: PluginHold): string {
  if (hold.why === "kept") return t("updates.keptPlugin", { name: hold.name });
  return hold.why === "pinned"
    ? t("updates.pinned", { name: hold.name, version: hold.version ?? "" })
    : t("updates.bySource", { name: hold.name, where: wherePhrase(hold) });
}

/** The server's one line after an automatic update that worked: old news once anything newer is known. */
const AUTO_UPDATED = /^hz is up to date: (.+), updated automatically\.$/;

/** "at 10:45" while the countdown runs, "after 10:45" while it waits for its window, else "soon". */
function installsWhen(plan: AutoUpdateStatus, now: Date): string {
  const at = parse(plan.apply_at);
  if (plan.phase === "countdown" && at) return t("updates.when.at", { when: whenText(at, now) });
  const window = parse(plan.next_window_at);
  if (window && window.getTime() > now.getTime()) return t("updates.when.after", { when: whenText(window, now) });
  return t("updates.when.soon");
}

const pluginCount = (count: number): string =>
  count === 1 ? t("updates.count.one") : t("updates.count.many", { count });

/** The headline of an update that installs by itself: what, and when. */
function readyHeadline(core: string | null, plugins: number, when: string): string {
  if (core && plugins > 0) return t("updates.head.readyBoth", { version: core, plugins: pluginCount(plugins), when });
  if (core) return t("updates.head.ready", { version: core, when });
  return plugins === 1 ? t("updates.head.pluginOne", { when }) : t("updates.head.pluginMany", { count: plugins, when });
}

/** One time for "last checked", and what it covers: the older of the two when both answered. */
function lastCheckedText(core: Date | null, plugins: Date | null, now: Date): string | null {
  if (core && plugins) {
    const older = core.getTime() <= plugins.getTime() ? core : plugins;
    return t("updates.lastChecked.both", { when: whenText(older, now) });
  }
  if (core) return t("updates.lastChecked.core", { when: whenText(core, now) });
  return plugins ? t("updates.lastChecked.plugins", { when: whenText(plugins, now) }) : null;
}

/** Every line of the pane for these facts. */
export function describe(input: Inputs): View {
  const { status, plan, now } = input;
  const rows: Row[] = [];
  const lastOk = parse(status?.last_ok_at);
  const fresh = lastOk !== null && now.getTime() - lastOk.getTime() < FRESH_MS && status?.check_failed !== true;
  const plugins = Object.entries(plan?.plugins ?? {});
  const holds = plan?.holds ?? [];
  const held = plan?.held ?? plan?.development ?? null;
  const planOff = plan?.phase === "off";
  const applying = input.phase !== null || plan?.phase === "applying";
  // The newest published release, when it is newer than this one. It may not be cleared to install by itself yet.
  const newest = status?.available && status.latest ? status.latest : null;
  // What automatic updates will install: an accepted release, old enough. None while they are off.
  const ready = plan && !planOff ? plan.core : null;
  // Automatic updates are off: nothing is asked about safety checks, and only a person installs.
  // The same holds while the server's plan can't be read: only what is published is known.
  // Automatic updates are on but did not get to look at hz (yet): the same, nothing is claimed about its checks.
  const looked = plan?.core_checked === true;
  const byHand = planOff || input.edge === true;
  const unasked = status !== undefined && (plan === undefined || (!planOff && !looked && !plan.core));
  const manual = byHand || unasked ? newest : null;
  // The newest release is published but automatic updates don't install it yet. An older release that a newer one
  // replaced (`core_held` below the newest) is never named: it is no target, by hand or automatically.
  const waiting = plan && !planOff && !manual && newest && newest !== ready ? newest : null;
  const count = (ready || manual ? 1 : 0) + plugins.length;

  // What is being installed, or was just installed or refused.
  const said = input.message ?? (AUTO_UPDATED.test(plan?.message ?? "") ? null : plan?.message) ?? null;
  if (applying && input.phase) rows.push({ id: "applying", tone: "warn", text: input.phase, busy: true });
  else if (!applying && said && said !== input.problem)
    // The failure is told once, in the problem row below, not again as the plan's message.
    rows.push({ id: "message", tone: "off", text: said });
  if (input.problem) rows.push({ id: "problem", tone: "bad", text: input.problem, alert: true });
  // A failure stays told after its message was read or a restart, until an update works (zeqvc).
  const failure = plan?.last_failure;
  const failedAt = parse(failure?.at);
  const autoFailed = Boolean(failure && failedAt && !applying && !input.problem);
  if (failure && autoFailed && !rows.some((row) => row.id === "message"))
    rows.push({ id: "last-failure", tone: "off", text: failure.reason, logs: true });

  // Heinzel itself: the headline, then who acts next.
  const loading = status === undefined && !input.statusFailed;
  const coreUnknown =
    status === undefined ? input.statusFailed : status.check_failed === true || (!fresh && lastOk !== null);
  const neverAsked = status !== undefined && lastOk === null && status.check_failed !== true;
  const allCurrent =
    !applying &&
    !input.problem &&
    status !== undefined &&
    fresh &&
    newest === null &&
    !ready &&
    plan !== undefined &&
    !planOff &&
    plan.core_checked !== false &&
    plan.plugins_checked === true &&
    plugins.length === 0 &&
    holds.length === 0;
  const desktop = status?.desktop?.behind ? status.desktop : null;
  let kind: Kind;
  let headline: string;
  if (applying) {
    kind = "updating";
    headline = t("updates.applying");
  } else if (input.problem) {
    kind = "failed";
    headline = t("updates.head.failed");
  } else if (status?.installed) {
    kind = "restart";
    headline = t("updates.head.restart", { version: status.installed });
  } else if (autoFailed && failedAt) {
    kind = "auto-failed";
    headline = t("updates.head.autoFailed", { when: whenText(failedAt, now) });
    const retry = parse(plan?.next_window_at);
    if (retry && retry.getTime() > now.getTime())
      rows.push({ id: "next", tone: "off", text: t("updates.next.retry", { when: whenText(retry, now) }) });
  } else if (plan && !planOff && (ready || plugins.length > 0)) {
    kind = "ready";
    headline = readyHeadline(ready, plugins.length, installsWhen(plan, now));
    rows.push({ id: "next", tone: "off", text: t("updates.next.auto") });
  } else if (manual) {
    kind = "manual";
    // Why nothing installs by itself here (development, checks off) stands beside the switch, not twice.
    headline = t(
      !byHand || held ? "updates.head.available" : planOff ? "updates.head.manual" : "updates.head.manualEdge",
      { latest: manual },
    );
    if (byHand && !held) rows.push({ id: "next", tone: "off", text: t("updates.next.manual") });
  } else if (waiting && status) {
    kind = "waiting";
    headline = t("updates.head.waiting", { current: status.current, latest: waiting });
  } else if (desktop && status) {
    // Nothing newer for the server, but the desktop app on this Mac is older than it: that is what to act on.
    kind = "desktop";
    headline = t("updates.desktopBehind", { app: desktop.version ?? "", version: status.current });
  } else if (held && plan?.held) {
    kind = "off";
    headline = t("updates.head.off");
  } else if (loading || neverAsked) {
    kind = "checking";
    headline = t("updates.checking");
  } else if (coreUnknown) {
    kind = "unknown";
    headline = t("updates.coreUnknown");
    const known = lastOk ? t("updates.lastGood", { when: whenText(lastOk, now) }) : t("updates.neverChecked");
    const why = plan?.error ?? status?.check_error;
    rows.push({ id: "core", tone: "off", text: why ?? known, detail: why ? known : undefined });
  } else if (allCurrent && status) {
    kind = "current";
    headline = t("updates.head.current", { version: status.current });
  } else {
    kind = "core-current";
    headline = t("updates.head.coreCurrent", { version: status?.current ?? plan?.version ?? "" });
  }
  // Plugins install by themselves while nothing is known about the newer hz: it is still named, without a claim.
  if (manual && kind === "ready")
    rows.push({ id: "core-available", tone: "off", text: t("updates.head.available", { latest: manual }) });
  // A newer release that is published but not cleared yet: what it waits for, and that nobody has to act.
  if (waiting && kind !== "updating" && kind !== "restart")
    rows.push({
      id: "core-waiting",
      tone: "off",
      text: t("updates.waiting", { version: waiting }),
      detail: t("updates.waitingNext"),
    });

  // Plugins: only the ones that differ from "current" get a line.
  for (const [name, version] of plugins)
    rows.push({ id: `plugin:${name}`, tone: "warn", text: t("updates.pluginAvailable", { name, version }) });
  // Each plugin held back gets its own line: one from a git checkout or a folder can be updated by a person here.
  for (const hold of holds)
    rows.push({
      id: `hold:${hold.name}`,
      tone: "off",
      text: holdText(hold),
      keep: hold.why === "kept" ? hold.name : undefined,
      unpin: hold.why === "pinned" ? hold.name : undefined,
      refresh: hold.why === "source" ? hold.name : undefined,
    });
  let pluginsUnknown = false;
  if (plan === undefined) {
    pluginsUnknown = status !== undefined;
    if (pluginsUnknown) rows.push({ id: "plugins", tone: "off", text: t("updates.pluginsUnknown") });
  } else if (planOff) {
    pluginsUnknown = true;
    if (!held)
      rows.push({
        id: "plugins",
        tone: "off",
        text: t("updates.pluginsNotChecked"),
        // The headline already says that automatic updates are off; any other reason is told here.
        detail: kind === "manual" ? undefined : (plan.reason ?? undefined),
      });
  } else if (plan.plugins_checked === false) {
    pluginsUnknown = true;
    rows.push({ id: "plugins", tone: "off", text: t("updates.pluginsUnknown"), detail: plan.error ?? undefined });
  } else if (plan.plugins_checked == null) {
    pluginsUnknown = true;
    if (!loading) rows.push({ id: "plugins", tone: "off", text: t("updates.pluginsChecking"), busy: true });
  }

  // One time for both checks, and what it covers; each check's own time is a fact for the details.
  const pluginsAt = plan?.plugins_checked === true ? parse(plan.checked_at) : null;
  const lastChecked = lastCheckedText(lastOk, pluginsAt, now);
  const facts: string[] = [];
  if (status) {
    facts.push(t("updates.fact.installed", { version: status.current }));
    if (!status.latest) facts.push(t("updates.fact.newestUnknown"));
    else if (!newest) facts.push(t("updates.fact.newestIs", { version: status.latest }));
    else if (newest === ready) facts.push(t("updates.fact.newestReady", { version: newest }));
    else if (waiting) facts.push(t("updates.fact.newestWaiting", { version: newest }));
    else facts.push(t("updates.fact.newest", { version: newest }));
  }
  if (lastOk) facts.push(t("updates.fact.checkedCore", { when: whenText(lastOk, now) }));
  if (pluginsAt) facts.push(t("updates.fact.checkedPlugins", { when: whenText(pluginsAt, now) }));
  for (const line of plan?.plugins_held ?? []) facts.push(line);
  if (plan?.enabled) facts.push(t("updates.fact.every"));

  if (input.checked) rows.unshift({ id: "checked", tone: "off", text: checkedText(input.checked, plan, now) });

  // Heinzel is confirmed current but something else is not: the icon keeps its own, honest colour.
  const tone: State = input.problem ? "bad" : count > 0 ? "warn" : allCurrent ? "ok" : "off";
  const unknownSomewhere = coreUnknown || pluginsUnknown || input.planFailed;
  const parts: Part[] = [
    ...(ready ? [{ id: "core", label: t("updates.part.core") }] : []),
    ...plugins.map(([name]) => ({ id: `plugin:${name}`, label: name })),
  ];
  return {
    kind,
    headline,
    lastChecked,
    facts,
    tone,
    available: count > 0,
    rows,
    count,
    canRetry: unknownSomewhere && !applying,
    allCurrent,
    parts,
  };
}
