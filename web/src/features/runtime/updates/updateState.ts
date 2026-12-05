// What the Updates pane says, decided in one place: one plain line per thing that differs (Heinzel itself, each
// plugin), each with what to do about it. Pure, so every state is tested without rendering. Green ("ok") is claimed
// only when a fresh check confirmed Heinzel and every plugin; anything unknown stays neutral, never green.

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
};

export type View = {
  /** The footer icon's state. */
  tone: State;
  /** Whether any update is known, for the footer icon's name and pulse. */
  available: boolean;
  rows: Row[];
  /** Everything known to be newer, for the button: one thing says "Update now", several "Update all". */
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

/** Every line of the pane for these facts. */
export function describe(input: Inputs): View {
  const { status, plan, now } = input;
  const rows: Row[] = [];
  const lastOk = parse(status?.last_ok_at);
  const fresh = lastOk !== null && now.getTime() - lastOk.getTime() < FRESH_MS && status?.check_failed !== true;
  const coreNews = status?.available ? (status.latest ?? "") : (plan?.core ?? null);
  const plugins = Object.entries(plan?.plugins ?? {});
  const holds = plan?.holds ?? [];
  const held = plan?.held ?? plan?.development ?? null;
  const planOff = plan?.phase === "off";
  const applying = input.phase !== null || plan?.phase === "applying";
  const count = (coreNews ? 1 : 0) + plugins.length;

  // What is being installed, or was just installed or refused.
  if (applying) rows.push({ id: "applying", tone: "warn", text: input.phase ?? t("updates.applying"), busy: true });
  else if ((input.message ?? plan?.message) && (input.message ?? plan?.message) !== input.problem)
    // The failure is told once, in the problem row below, not again as the plan's message.
    rows.push({ id: "message", tone: "off", text: (input.message ?? plan?.message) as string });
  if (input.problem) rows.push({ id: "problem", tone: "bad", text: input.problem, alert: true });
  // A failure stays told after its message was read or a restart, until an update works (zeqvc).
  const failure = plan?.last_failure;
  const failedAt = parse(failure?.at);
  if (failure && failedAt && !applying && !rows.some((row) => row.id === "message" || row.id === "problem"))
    rows.push({
      id: "last-failure",
      tone: "off",
      text: t("updates.lastFailed", { when: whenText(failedAt, now) }),
      detail: failure.reason,
      logs: true,
    });

  // Heinzel itself.
  const loading = status === undefined && !input.statusFailed;
  const coreUnknown =
    status === undefined ? input.statusFailed : status.check_failed === true || (!fresh && lastOk !== null);
  const neverAsked = status !== undefined && lastOk === null && status.check_failed !== true;
  if (coreNews) {
    rows.push({ id: "core", tone: "warn", text: t("updates.coreAvailable", { version: coreNews }) });
  } else if (held && plan?.held) {
    rows.push({ id: "core", tone: "off", text: held });
  } else if (loading || neverAsked) {
    rows.push({ id: "core", tone: "off", text: t("updates.checking"), busy: true });
  } else if (coreUnknown) {
    const known = lastOk ? t("updates.lastGood", { when: whenText(lastOk, now) }) : t("updates.neverChecked");
    const why = plan?.error ?? status?.check_error;
    const detail = why ? `${why} ${known}` : known;
    rows.push({ id: "core", tone: "off", text: t("updates.coreUnknown"), detail });
  } else if (status) {
    rows.push({
      id: "core",
      tone: "ok",
      text: t("updates.coreCurrent", { version: status.current, when: whenText(lastOk as Date, now) }),
    });
  }

  // A newer release automatic updates hold back until it is accepted: said once, under the Heinzel line.
  if (plan?.core_held && !planOff)
    rows.push({ id: "core-held", tone: "off", text: t("updates.coreHeld", { version: plan.core_held }) });

  // Plugins: only the ones that differ from "current" get a line.
  for (const [name, version] of plugins)
    rows.push({ id: `plugin:${name}`, tone: "warn", text: t("updates.pluginAvailable", { name, version }) });
  // Several plugins from the same kind of source share one line; their names and the command go to its detail.
  const bySource = new Map<string, PluginHold[]>();
  for (const hold of holds)
    if (hold.why === "source") bySource.set(hold.how ?? "link", [...(bySource.get(hold.how ?? "link") ?? []), hold]);
  for (const hold of holds) {
    const group = hold.why === "source" ? (bySource.get(hold.how ?? "link") ?? [hold]) : [hold];
    if (group.length > 1) {
      if (group[0] !== hold) continue;
      rows.push({
        id: `hold:${hold.how ?? "link"}`,
        tone: "off",
        text: t("updates.bySourceMany", { count: String(group.length), where: wherePhrase(hold) }),
        detail: t("updates.bySourceManyDetail", { names: group.map((entry) => entry.name).join(", ") }),
        unpin: undefined,
      });
      continue;
    }
    rows.push({
      id: `hold:${hold.name}`,
      tone: "off",
      text: holdText(hold),
      keep: hold.why === "kept" ? hold.name : undefined,
      unpin: hold.why === "pinned" ? hold.name : undefined,
    });
  }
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
        detail: plan.reason ?? undefined,
      });
  } else if (plan.plugins_checked === false) {
    pluginsUnknown = true;
    rows.push({ id: "plugins", tone: "off", text: t("updates.pluginsUnknown"), detail: plan.error ?? undefined });
  } else if (plan.plugins_checked == null) {
    pluginsUnknown = true;
    if (!loading) rows.push({ id: "plugins", tone: "off", text: t("updates.pluginsChecking"), busy: true });
  }

  // When plugins were last looked at, said once under the core line; the core line names its own check.
  const pluginsAt = plan?.plugins_checked === true ? parse(plan.checked_at) : null;
  const coreRow = rows.find((row) => row.id === "core");
  if (pluginsAt && coreRow && !coreRow.detail)
    coreRow.detail = t("updates.pluginsCheckedAt", { when: whenText(pluginsAt, now) });

  const allCurrent =
    !applying &&
    !input.problem &&
    status !== undefined &&
    fresh &&
    coreNews === null &&
    plan !== undefined &&
    !planOff &&
    plan.core_checked !== false &&
    plan.plugins_checked === true &&
    plugins.length === 0 &&
    holds.length === 0;
  if (allCurrent && rows.length === 1 && rows[0]?.id === "core") rows[0].tone = "ok";
  if (input.checked) rows.unshift({ id: "checked", tone: "off", text: checkedText(input.checked, plan, now) });

  // Heinzel is confirmed current but something else is not: the Heinzel line keeps its own, honest colour.
  const tone: State = input.problem ? "bad" : count > 0 ? "warn" : allCurrent ? "ok" : "off";
  const unknownSomewhere = coreUnknown || pluginsUnknown || input.planFailed;
  const parts: Part[] = [
    ...(coreNews ? [{ id: "core", label: t("updates.part.core") }] : []),
    ...plugins.map(([name]) => ({ id: `plugin:${name}`, label: name })),
  ];
  return { tone, available: count > 0, rows, count, canRetry: unknownSomewhere && !applying, allCurrent, parts };
}
