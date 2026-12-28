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
  /**
   * The channel hz follows. On `main` automatic updates never move hz itself: a person does. On `dev` they install
   * an accepted release candidate like a stable release, and name the one they hold back with why.
   */
  channel?: string | null;
  /** How old a release must be before automatic updates install it, in hours (`hz.auto_update_min_age_hours`). */
  minAgeHours?: number | null;
  /** The click was refused because what would be installed changed since the pane showed it. */
  changed?: boolean;
};

/** The overall state the headline names; exactly one holds. */
export type Kind =
  | "updating"
  | "failed"
  | "restart"
  | "changed"
  | "auto-failed"
  | "blocked"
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
  /**
   * Why automatic updates do not install the newest release yet, in one or two sentences; null when they do, or when
   * nothing is known about it. The confirmation before a click says the same words.
   */
  waitingWhy: string | null;
  /** The release automatic updates install by themselves, when one is waiting for its time. */
  ready: string | null;
  /** Automatic updates are in charge of what is newer: installing here is an option, never a need. */
  automatic: boolean;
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
  if (hold.why === "pinned") return t("updates.pinned", { name: hold.name, version: hold.version ?? "" });
  // One commit of a repository on the network: nothing to look for, so nothing for the person to do.
  if (hold.how === "unread") return t("updates.unread", { name: hold.name });
  if (hold.how === "commit") return t("updates.atCommit", { name: hold.name });
  return t("updates.bySource", { name: hold.name, where: wherePhrase(hold) });
}

/** The server's one line after an automatic update that worked: old news once anything newer is known. */
export const AUTO_UPDATED = /^hz is up to date: (.+), updated automatically\.$/;

/** The server's reason while automatic updates are switched off, as opposed to impossible here. */
const AUTO_OFF = /^Automatic updates are off\./;

/** How long the server waits after a failed automatic update before it tries the same news again. */
const RETRY_HOLD_MS = 6 * 60 * 60 * 1000;

/** Two check times further apart than this are told apart in the details; closer, one time says both. */
const SAME_CHECK_MS = 30 * 60 * 1000;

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

/** What waits to install by itself, in a few words: "0.9.94", "0.9.94 and 2 plugin updates", "1 plugin update". */
function pendingWords(core: string | null, plugins: number): string {
  if (core && plugins > 0) return t("updates.target.and", { first: core, second: pluginCount(plugins) });
  return core ?? pluginCount(plugins);
}

const later = (a: Date | null, b: Date | null): Date | null =>
  a && b ? (a.getTime() >= b.getTime() ? a : b) : (a ?? b);

/**
 * One time for "last checked", and what it covers: the older of the two when both answered. While a check fails the
 * time is the last one that worked, and the line says so.
 */
function lastCheckedText(core: Date | null, plugins: Date | null, now: Date, failing: boolean): string | null {
  const said = (which: "both" | "core" | "plugins", when: Date) =>
    t(failing ? `updates.lastOk.${which}` : `updates.lastChecked.${which}`, { when: whenText(when, now) });
  if (core && plugins) return said("both", core.getTime() <= plugins.getTime() ? core : plugins);
  if (core) return said("core", core);
  return plugins ? said("plugins", plugins) : null;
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
  // hz on main is moved by a person; what a click installs there is that branch's newest build, which no published
  // version number names. On Dev automatic updates move hz too, by the release candidate's version.
  const byChannel = input.channel === "main";
  // Where the server itself asks for hz: on Dev and main its own look is the one that counts.
  const early = input.channel === "dev" || input.channel === "beta";
  const serverAsks = byChannel || early;
  // Whether this installation can be updated from this pane at all.
  const canHere = status?.supported === true;
  // The newest published release, when it is newer than this one. It may not be cleared to install by itself yet.
  const newest = status?.available && status.latest ? status.latest : null;
  // What automatic updates will install: an accepted release, old enough. None while they are off.
  const ready = plan && !planOff ? plan.core : null;
  // Automatic updates are off: nothing is asked about safety checks, and only a person installs.
  // The same holds while the server's plan can't be read: only what is published is known.
  // Automatic updates are on but did not get to look at hz (yet): the same, nothing is claimed about its checks.
  const looked = plan?.core_checked === true;
  const byHand = planOff || byChannel;
  const unasked = status !== undefined && (plan === undefined || (!planOff && !looked && !plan.core));
  const manual = byHand || unasked ? newest : null;
  // The newest release is published but automatic updates don't install it yet. An older release that a newer one
  // replaced (`core_held` below the newest) is never named: it is no target, by hand or automatically.
  const waiting = plan && !planOff && !manual && newest && newest !== ready ? newest : null;
  const pending = Boolean(plan && !planOff && (ready || plugins.length > 0));
  const count = (ready || manual ? 1 : 0) + plugins.length;

  // A failed automatic update. The server holds the same news for six hours and then tries again: only during that
  // hold is the failure the state. Afterwards, or once nothing waits any more, it is a past event in one line, and
  // the server's stored words ("will try again in 6 hours") are no longer repeated.
  const failure = plan?.last_failure;
  const failedAt = parse(failure?.at);
  const retryAt = parse(plan?.next_window_at);
  const holding =
    failedAt !== null &&
    pending &&
    plan?.phase === "waiting" &&
    retryAt !== null &&
    retryAt.getTime() > now.getTime() &&
    now.getTime() - failedAt.getTime() <= RETRY_HOLD_MS;
  const autoFailed = Boolean(failure && holding && !applying && !input.problem && !input.changed);
  // An update that went through since, by hand or by itself, settles it: nothing about it is left to do or to know.
  const installedAt = parse(status?.installed_at);
  const settled = failedAt !== null && installedAt !== null && installedAt.getTime() > failedAt.getTime();
  const pastFailure = Boolean(failure && failedAt && !holding);

  // What is being installed, or was just installed or refused.
  const planSaid = AUTO_UPDATED.test(plan?.message ?? "") || pastFailure ? null : (plan?.message ?? null);
  const said = input.message ?? planSaid;
  if (applying && input.phase) rows.push({ id: "applying", tone: "warn", text: input.phase, busy: true });
  else if (!applying && said && said !== input.problem)
    // The failure is told once, in the problem row below, not again as the plan's message.
    rows.push({ id: "message", tone: "off", text: said, logs: autoFailed });
  if (input.problem) rows.push({ id: "problem", tone: "bad", text: input.problem, alert: true });
  if (input.changed && !input.problem && !applying)
    rows.push({ id: "changed", tone: "off", text: t("updates.plan.changed"), alert: true });
  // A failure stays told after its message was read or a restart, until an update works (zeqvc).
  if (failure && failedAt && !applying && !input.problem) {
    if (autoFailed && !rows.some((row) => row.id === "message"))
      rows.push({ id: "last-failure", tone: "off", text: failure.reason, logs: true });
    else if (pastFailure && !settled)
      rows.push({
        id: "last-failure",
        tone: "off",
        text: t("updates.failedEarlier", { when: whenText(failedAt, now) }),
        detail: failure.reason,
        logs: true,
      });
  }
  // Something the server says stands in the way of what waits: it does not install "soon", and somebody may have to
  // act. The server's own line (the message row above) is the reason.
  // The server says so itself (`blocked`), also after its message was read away. An older server sends no such
  // field: there its message while the plan waits is the only sign, as before.
  const blockedWhy = plan?.blocked === undefined ? (plan?.phase === "waiting" ? planSaid : null) : plan.blocked;
  const blocked = pending && !holding && !applying && Boolean(blockedWhy) && !input.message;
  if (blocked && blockedWhy && !rows.some((row) => row.id === "message"))
    rows.push({ id: "message", tone: "off", text: blockedWhy });

  // Heinzel itself: the headline, then who acts next.
  const loading = status === undefined && !input.statusFailed;
  const coreUnknown =
    status === undefined ? input.statusFailed : status.check_failed === true || (!fresh && lastOk !== null);
  const neverAsked = status !== undefined && lastOk === null && status.check_failed !== true;
  const allCurrent =
    !applying &&
    !input.problem &&
    !input.changed &&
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
  const unknownRow = (): Row => {
    const known = lastOk ? null : t("updates.neverChecked");
    const why = plan?.error ?? status?.check_error ?? known;
    return {
      id: "core",
      tone: "off",
      text: why ?? t("updates.triesAgain"),
      detail: why ? t("updates.triesAgain") : undefined,
    };
  };
  let kind: Kind;
  let headline: string;
  if (applying) {
    kind = "updating";
    headline = t("updates.applying");
  } else if (input.problem) {
    kind = "failed";
    headline = t("updates.head.failed");
  } else if (input.changed) {
    kind = "changed";
    headline = t("updates.head.changed");
  } else if (status?.installed) {
    kind = "restart";
    headline = t("updates.head.restart", { version: status.installed });
  } else if (autoFailed && failedAt) {
    kind = "auto-failed";
    const when = whenText(failedAt, now);
    headline = ready
      ? t("updates.head.autoFailedCore", { version: ready, when })
      : t("updates.head.autoFailed", { when });
    if (retryAt)
      rows.push({ id: "next", tone: "off", text: t("updates.next.retry", { when: whenText(retryAt, now) }) });
  } else if (blocked) {
    kind = "blocked";
    headline = t("updates.head.blocked", { what: pendingWords(ready, plugins.length) });
  } else if (pending && coreUnknown) {
    // Offline or rate-limited: what was found earlier is still named, without a time it can't keep.
    kind = "unknown";
    headline = t("updates.coreUnknown");
    rows.push(unknownRow());
    rows.push({
      id: "found",
      tone: "off",
      text: t("updates.foundEarlier", { what: pendingWords(ready, plugins.length) }),
      detail: t("updates.foundEarlierNext"),
    });
  } else if (plan && pending) {
    kind = "ready";
    headline = readyHeadline(ready, plugins.length, installsWhen(plan, now));
    rows.push({ id: "next", tone: "off", text: t("updates.next.auto") });
  } else if (manual) {
    kind = "manual";
    // Why nothing installs by itself here (development, checks off) stands beside the switch, not twice.
    const autoOff = planOff && !held && AUTO_OFF.test(plan?.reason ?? "");
    const here = canHere && !held && (byChannel || autoOff);
    headline = byChannel
      ? t(here ? "updates.head.buildHere" : "updates.head.build")
      : t(here ? "updates.head.manual" : "updates.head.available", { latest: manual });
    if (byChannel && !held) rows.push({ id: "next", tone: "off", text: t("updates.next.channel") });
    else if (autoOff) rows.push({ id: "next", tone: "off", text: t("updates.next.manual") });
    else if (planOff && !held && plan?.reason) rows.push({ id: "next", tone: "off", text: plan.reason });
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
    rows.push(unknownRow());
  } else if (allCurrent && status) {
    kind = "current";
    headline = t("updates.head.current", { version: status.current });
  } else {
    kind = "core-current";
    headline = t("updates.head.coreCurrent", { version: status?.current ?? plan?.version ?? "" });
  }
  // Plugins install by themselves while nothing is known about the newer hz: it is still named, without a claim.
  if (manual && !byChannel && (kind === "ready" || kind === "blocked" || kind === "auto-failed"))
    rows.push({ id: "core-available", tone: "off", text: t("updates.head.available", { latest: manual }) });
  // A newer release that is published but that automatic updates do not install yet. Why, as far as the server's
  // facts tell it: a failure put it back, its safety checks have no result (`core_held` names it), it is younger
  // than the waiting time (the server skipped it without asking), or the server has not looked since it appeared.
  let waitingWhy: string | null = null;
  if (waiting && plan) {
    const lookedAt = parse(plan.checked_at);
    const hours = input.minAgeHours;
    // The server's own words come first: after a release that didn't start they say so, and what goes on.
    if (plan.core_held === waiting && plan.core_held_reason) waitingWhy = plan.core_held_reason;
    else if (failure && !ready) waitingWhy = `${t("updates.why.failed")} ${t("updates.why.failedNext")}`;
    else if (plan.core_held === waiting) waitingWhy = `${t("updates.why.verdict")} ${t("updates.why.verdictNext")}`;
    else if (!looked || (lookedAt && lastOk && lookedAt.getTime() < lastOk.getTime()))
      waitingWhy = `${t("updates.why.unlooked")} ${t("updates.why.nothing")}`;
    // On Dev the server names every release it holds; without its words, no reason is guessed.
    else if (early) waitingWhy = `${t("updates.why.unsaid")} ${t("updates.why.nothing")}`;
    else
      waitingWhy = `${hours ? t("updates.why.young", { hours }) : t("updates.why.youngUnknown")} ${t("updates.why.nothing")}`;
    if (kind !== "updating" && kind !== "restart")
      rows.push({
        id: "core-waiting",
        tone: "off",
        text: t(ready ? "updates.waitingNewer" : "updates.waiting", { version: waiting }),
        detail: waitingWhy,
      });
  }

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
      detail: hold.how === "unread" ? (hold.reason ?? undefined) : undefined,
      refresh: hold.why === "source" && hold.how !== "commit" && hold.how !== "unread" ? hold.name : undefined,
    });
  // The headline of a failed check already says it for hz and the plugins: no second "couldn't check" line.
  const toldUnknown = kind === "unknown";
  let pluginsUnknown = false;
  if (plan === undefined) {
    pluginsUnknown = status !== undefined;
    if (pluginsUnknown && !toldUnknown) rows.push({ id: "plugins", tone: "off", text: t("updates.pluginsUnknown") });
  } else if (planOff) {
    pluginsUnknown = true;
    if (!held)
      rows.push({
        id: "plugins",
        tone: "off",
        // The pane asks the plugins itself when it opens (the button's plan); nothing asks them in the background.
        text: t(canHere ? "updates.pluginsOnOpen" : "updates.pluginsNotChecked"),
        // The reason is told once: as the "next" line under a newer release, else here.
        detail: kind === "manual" ? undefined : (plan.reason ?? undefined),
      });
  } else if (plan.plugins_checked === false) {
    pluginsUnknown = true;
    if (!toldUnknown)
      rows.push({ id: "plugins", tone: "off", text: t("updates.pluginsUnknown"), detail: plan.error ?? undefined });
  } else if (plan.plugins_checked == null) {
    pluginsUnknown = true;
    if (!loading) rows.push({ id: "plugins", tone: "off", text: t("updates.pluginsChecking"), busy: true });
  }

  // One time for both checks, and what it covers; each check's own time is a fact for the details. The server's own
  // look counts for hz on Dev and main, where it is the one that asks.
  const lookedAt = parse(plan?.checked_at);
  const coreAt = serverAsks ? later(lastOk, plan?.core_checked === true ? lookedAt : null) : lastOk;
  const pluginsAt = plan?.plugins_checked === true ? lookedAt : null;
  const failing = status?.check_failed === true || plan?.core_checked === false || plan?.plugins_checked === false;
  const lastChecked = lastCheckedText(coreAt, pluginsAt, now, failing);
  const facts: string[] = [];
  if (status) {
    facts.push(t("updates.fact.installed", { version: status.current }));
    if (byChannel) facts.push(t("updates.fact.channel", { channel: input.channel ?? "" }));
    else if (!status.latest) facts.push(t("updates.fact.newestUnknown"));
    else if (!newest) facts.push(t("updates.fact.newestIs", { version: status.latest }));
    // "Installs by itself" only while that is what happens next: not after a failure, a block or a failed check.
    else if (newest === ready && kind === "ready") facts.push(t("updates.fact.newestReady", { version: newest }));
    else if (waiting) facts.push(t("updates.fact.newestWaiting", { version: newest }));
    else facts.push(t("updates.fact.newest", { version: newest }));
  }
  if (coreAt && pluginsAt && Math.abs(coreAt.getTime() - pluginsAt.getTime()) > SAME_CHECK_MS) {
    facts.push(t("updates.fact.checkedCore", { when: whenText(coreAt, now) }));
    facts.push(t("updates.fact.checkedPlugins", { when: whenText(pluginsAt, now) }));
  }
  for (const line of plan?.plugins_held ?? []) facts.push(line);
  if (plan?.enabled) facts.push(t("updates.fact.every", { minutes: input.channel === "dev" ? 5 : 30 }));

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
    waitingWhy,
    ready: pending ? ready : null,
    // A release that failed and was put back does not come by itself: there the click is the way, not an option.
    automatic: kind === "ready" || (kind === "waiting" && !(failure && !ready)),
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
