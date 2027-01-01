import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, LoaderCircle, RefreshCw, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { onMenuAction } from "@/about/menu";
import type { SchemaUpdatePlan } from "@/api/client";
import { useConfig } from "@/api/queries";
import { FooterItem } from "@/components/FooterItem";
import { PaneAction } from "@/components/PaneActions";
import { Progress, type ProgressSegment } from "@/components/Progress";
import { Button } from "@/components/ui/button";
import { AutoUpdateToggle } from "@/features/runtime/updates/AutoUpdateToggle";
import { autoLoadInstalledCore } from "@/features/runtime/updates/autoLoad";
import { type AutoUpdateStatus, checkNow, KEY, useAutoUpdateStatus } from "@/features/runtime/updates/autoUpdateApi";
import {
  canVerifyUpdate,
  finishUpdate,
  loadInstalledCore,
  PlanChanged,
  pendingUpdate,
  readUpdatePlan,
  readUpdateStatus,
  startUpdate,
  type UpdateAnswers,
  updateDesktopApp,
} from "@/features/runtime/updates/controller";
import {
  desktopRestartTarget,
  localMacClient,
  restartRefused,
  useDesktopCountdown,
} from "@/features/runtime/updates/desktopCountdown";
import { PaneChannel } from "@/features/runtime/updates/PaneChannel";
import { PluginKeep } from "@/features/runtime/updates/PluginKeep";
import { PluginRefresh } from "@/features/runtime/updates/PluginRefresh";
import { PluginUnpin } from "@/features/runtime/updates/PluginUnpin";
import { updateStatusPoll } from "@/features/runtime/updates/statusQuery";
import { UpdateLogs } from "@/features/runtime/updates/UpdateLogs";
import { UpdatePlanDetails } from "@/features/runtime/updates/UpdatePlanDetails";
import { updateLine, useUpdateLine } from "@/features/runtime/updates/updateLine";
import { type Checked, describe, partSegments, whenText } from "@/features/runtime/updates/updateState";
import { type Mode, target } from "@/features/runtime/updates/updateTarget";
import { reloadHeld, saveOpenWork, workOnScreen } from "@/features/runtime/updates/work";
import { t } from "@/i18n";
import { PendingRestartPreview } from "@/layout/SettingsRestartBar";
import { useNoticePlace } from "@/lib/noticePlace";
import { type Phase, requestDrivenOperation, startOperation, useOperationRun } from "@/lib/operationRun";
import { cn } from "@/lib/utils";
import { zoneDateTime } from "@/lib/zoneTime";

/** The explicit update action and its progress dialog share the same operation. */
const updateCall = () => ({
  path: "/system/update",
  method: "POST" as const,
  query: { yes: true },
  command: "hz system update --yes",
  summary: t("updates.dialogTitle"),
  read_only: false,
  show_command: true,
});

type ManualUpdate = {
  report: (phases: Phase[]) => void;
  desktop: boolean;
  /** The plan the button named: its token goes with the install, and the server installs exactly it or nothing. */
  reviewed: SchemaUpdatePlan;
  showChangedPlan: (plan: SchemaUpdatePlan) => void;
};

function updateRecoveryState(): "none" | "inspect" | "verify" {
  const receipt = pendingUpdate();
  return receipt ? (canVerifyUpdate(receipt) ? "verify" : "inspect") : "none";
}

/** The pane reads what an update would install when it opens: it is mounted only while the pane shows. */
function OnOpen({ run, closed }: Readonly<{ run: () => void; closed: () => void }>) {
  const first = useRef({ run, closed });
  useEffect(() => {
    const { run, closed } = first.current;
    run();
    return closed;
  }, []);
  return null;
}

/** How long reading the plan may take; then the pane says so in words instead of waiting on. */
const PLAN_TIMEOUT_MS = 30_000;

/** How long the pane says how the asked-for check ended; the server looks at most once in this time. */
const CHECK_SAID_MS = 60_000;

/** The server answers a check it skipped with its last look's time, the one the pane already had. */
function checkOutcome(result: AutoUpdateStatus, lookedBefore: string | null | undefined): Checked {
  if (!result.checked_at || result.checked_at === lookedBefore) return "skipped";
  return result.core_checked === false || result.plugins_checked === false ? "partial" : "done";
}

/** Inspect the pane first; its update button uses the existing installer and verified lifecycle. */
export function UpdateStatus() {
  const planQuery = useAutoUpdateStatus();
  const plan = planQuery.data;
  const watchDesktop = Boolean(plan?.enabled && localMacClient());
  const query = useQuery({ queryKey: ["web", "update-status"], ...updateStatusPoll(watchDesktop) });
  useUpdateLine(query.refetch);
  const queryClient = useQueryClient();
  const rereadStatus = () => queryClient.invalidateQueries({ queryKey: ["web", "update-status"] });
  const operation = useOperationRun();
  const updateDialogOpen = operation.stage !== "idle" && operation.call.path === "/system/update";
  const active = useRef<AbortController | null>(null);
  const mounted = useRef(true);
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState<string | null>(null);
  // The steps the update reports as it runs (the same list the operation dialog shows), kept after a failure.
  const [steps, setSteps] = useState<Phase[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [recovery, setRecovery] = useState<"none" | "inspect" | "verify">("none");
  const [message, setMessage] = useState<string | null>(null);
  // The last click was refused because what would be installed changed: nothing failed, the pane shows the new plan.
  const [changed, setChanged] = useState(false);
  const [openRequest, setOpenRequest] = useState(0);
  // The updater checks both core and plugin news, with its server-side rate limit. Refresh both views afterwards.
  const check = useMutation({
    mutationFn: async () => {
      console.info(JSON.stringify({ event: "web.update.check", outcome: "start" }));
      const lookedBefore = plan?.checked_at;
      const result = await checkNow();
      return { ...result, outcome: checkOutcome(result, lookedBefore) };
    },
    onSuccess: async (result) => {
      console.info(
        JSON.stringify({
          event: "web.update.check",
          outcome: "done",
          result: result.outcome,
          core_checked: result.core_checked,
          plugins_checked: result.plugins_checked,
        }),
      );
      await Promise.all([rereadStatus(), queryClient.invalidateQueries({ queryKey: KEY })]);
    },
    onError: () => console.info(JSON.stringify({ event: "web.update.check", outcome: "failed" })),
  });
  const { mutate: runCheck, reset: forgetCheck } = check;
  useEffect(() => {
    if (!check.isSuccess) return;
    const timer = window.setTimeout(forgetCheck, CHECK_SAID_MS);
    return () => window.clearTimeout(timer);
  }, [check.isSuccess, forgetCheck]);
  // The desktop app older than this server: the server quits, replaces and reopens it on its own.
  const desktopUpdate = useMutation({
    mutationFn: (automatic: boolean) => {
      saveOpenWork();
      return updateDesktopApp(AbortSignal.timeout(15_000), automatic);
    },
    onSuccess: () => {
      updateLine.hurry();
      console.info(JSON.stringify({ event: "web.update.desktop", outcome: "started" }));
    },
    onError: () => console.info(JSON.stringify({ event: "web.update.desktop", outcome: "failed" })),
  });
  const { mutate: runDesktopUpdate, reset: forgetDesktopUpdate } = desktopUpdate;
  // The update started, but this page is still here: it failed, and the server lets it be tried again by now.
  const desktopDue = Boolean(query.data?.desktop?.failures && !query.data.desktop.held);
  useEffect(() => {
    if (desktopUpdate.isSuccess && desktopDue) forgetDesktopUpdate();
  }, [desktopUpdate.isSuccess, desktopDue, forgetDesktopUpdate]);
  const desktopTarget = desktopRestartTarget(query.data);
  const restartDesktop = useCallback(
    () =>
      runDesktopUpdate(true, {
        onError: () => {
          if (desktopTarget) restartRefused(desktopTarget);
        },
      }),
    [runDesktopUpdate, desktopTarget],
  );
  // "Check for Updates…" in the desktop app menu opens this pane and does the same check.
  useEffect(
    () =>
      onMenuAction(["updates"], () => {
        setOpenRequest((count) => count + 1);
        runCheck();
      }),
    [runCheck],
  );
  const [includeDesktop, setIncludeDesktop] = useState(true);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewPlan, setPreviewPlan] = useState<SchemaUpdatePlan>();
  const preview = useMutation({
    mutationFn: () => readUpdatePlan(AbortSignal.timeout(PLAN_TIMEOUT_MS)),
    onSuccess: (next) => {
      setPreviewPlan(next);
      // The plan asked just now and knows more than the headline: read again what the server keeps since.
      if (next.target && query.data?.available === false) void rereadStatus();
    },
  });
  // hz on the main channel is moved by a person, never by automatic updates; on Dev they install candidates too.
  const config = useConfig();
  const settings = config.data?.settings;
  // Until the settings answered, the channel is unknown, and with it what a click installs: nothing is offered.
  const channelKnown = settings !== undefined;
  const setting = (key: string) => {
    const entry = settings?.find((item) => item.section === "hz" && item.key === key);
    return entry?.value ?? entry?.default;
  };
  const channelValue = setting("update_channel");
  const channel = typeof channelValue === "string" ? channelValue : null;
  const minAge = Number(setting("auto_update_min_age_hours"));
  const minAgeHours = Number.isFinite(minAge) && minAge > 0 ? minAge : null;
  // "Check for updates" names a plugin whose repository can't be read, and offers to skip it.
  const { mutate: readPreview } = preview;
  useEffect(() => {
    if (!check.isSuccess || check.submittedAt === 0) return;
    readPreview(undefined, {
      onSuccess: (next) => {
        if (next.plugins?.some((plugin) => plugin.action === "unreadable")) setPreviewOpen(true);
      },
    });
  }, [check.isSuccess, check.submittedAt, readPreview]);
  /**
   * `installed`: load that already installed core with a verified restart instead of installing anything.
   * `manual`: an explicit update whose preparation and result appear in one dialog.
   */
  const run = useCallback(async (resume: boolean, installed?: string, manual?: ManualUpdate) => {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    updateLine.hurry();
    setBusy(true);
    setProblem(null);
    setChanged(false);
    setSteps([]);
    try {
      // The click sends the plan it named, unread again: a release that appeared since makes the server refuse
      // (`PlanChanged`), and the pane shows the new plan before another click.
      const answers: UpdateAnswers | undefined = manual && {
        plan: manual.reviewed.token ?? "",
        desktop: manual.desktop && manual.reviewed.desktop === true,
      };
      const onPhase = (phase: string) => {
        if (mounted.current) setPhase(phase);
      };
      const answer = resume
        ? await finishUpdate(controller.signal)
        : installed
          ? await loadInstalledCore(installed, controller.signal, onPhase, undefined, (phases) => {
              if (mounted.current) setSteps(phases);
            })
          : await startUpdate(
              controller.signal,
              onPhase,
              undefined,
              (phases) => {
                if (mounted.current) setSteps(phases);
                manual?.report(phases);
              },
              answers,
            );
      if (mounted.current) {
        setSteps([]);
        setMessage(answer);
        setRecovery(updateRecoveryState());
        if (manual) {
          setPreviewPlan(undefined);
          setPreviewOpen(false);
        }
      }
      return answer;
    } catch (error) {
      if (mounted.current) {
        // A plan that changed is no failure: nothing was installed, and the pane shows what a click installs now.
        if (error instanceof PlanChanged) setChanged(true);
        else setProblem(error instanceof Error ? error.message : t("updates.failed"));
        try {
          setRecovery(updateRecoveryState());
        } catch {
          setRecovery("inspect");
        }
      }
      if (manual && error instanceof PlanChanged && error.plan && mounted.current) manual.showChangedPlan(error.plan);
      if (manual) throw error; // the same dialog shows why, with the steps so far
    } finally {
      active.current = null;
      if (mounted.current) {
        setBusy(false);
        setPhase(null);
      }
    }
  }, []);
  const status = query.data;
  const view = describe({
    status,
    statusFailed: query.isError,
    plan,
    planFailed: planQuery.isError,
    now: new Date(),
    phase,
    message,
    problem,
    checked: check.data?.outcome,
    channel,
    minAgeHours,
    changed,
  });
  // The one source of what a click installs: the plan the server previewed. The button, the line above it and the
  // details all read it, and the click sends its token, so the server installs exactly this or nothing.
  // While automatic updates are in charge the click is an option beside them; after their failure it is a second try.
  const mode: Mode = view.automatic ? "optional" : view.kind === "auto-failed" ? "retry" : "update";
  const aim = previewPlan && channelKnown ? target(previewPlan, { auto: plan, channel, mode }) : null;
  const install = () => {
    if (active.current || preview.isPending || !aim?.changes) return;
    const refreshStatus = () => void rereadStatus();
    // A release that has not passed its safety checks installs only after a confirmation that names it.
    const unchecked = aim.unchecked;
    const call = updateCall();
    const asked = unchecked ? { ...call, summary: t("updates.unchecked.title", { version: unchecked }) } : call;
    const requested = requestDrivenOperation(asked, {
      consent: unchecked
        ? [
            view.waitingWhy ?? t("updates.unchecked.what", { version: unchecked }),
            `${target(previewPlan as SchemaUpdatePlan, { auto: plan, channel }).line}.`,
          ]
        : [],
      action: unchecked ? t("updates.unchecked.action", { version: unchecked }) : aim.label,
      details: unchecked ? <PendingRestartPreview conditional /> : undefined,
      runningTitle: t("updates.dialogTitle"),
      doneTitle: t("updates.confirm.done"),
      running: t("updates.confirm.running"),
      run: (report) =>
        run(false, undefined, {
          report,
          desktop: includeDesktop,
          reviewed: previewPlan as SchemaUpdatePlan,
          showChangedPlan: (plan) => {
            setPreviewPlan(plan);
            setPreviewOpen(true);
          },
        }).finally(unchecked ? refreshStatus : () => {}),
    });
    if (requested && !unchecked) void startOperation(refreshStatus);
  };
  useEffect(() => {
    mounted.current = true;
    const first = new AbortController();
    // StrictMode's discarded setup must not cancel the real observation or start a mutation.
    void Promise.resolve().then(() => {
      if (first.signal.aborted) return;
      try {
        if (pendingUpdate()) void run(true);
      } catch (error) {
        setProblem(error instanceof Error ? error.message : t("updates.failed"));
        setRecovery("inspect");
      }
    });
    return () => {
      mounted.current = false;
      first.abort();
      active.current?.abort();
    };
  }, [run]);
  const countdown = useDesktopCountdown(
    desktopTarget,
    !query.isError &&
      !planQuery.isError &&
      plan?.enabled === true &&
      status?.current === plan.version &&
      plan.phase === "idle" &&
      !busy &&
      !updateDialogOpen &&
      problem === null &&
      recovery === "none" &&
      !desktopUpdate.isPending &&
      !desktopUpdate.isSuccess,
    (status?.app_idle ?? status?.idle) !== false,
    restartDesktop,
  );
  // A newer core is installed but this server still runs the old one (a restart was missed): load it on its own once
  // per version across windows, when the server is idle, nothing is open or running here and no other window acts.
  const installedCore = status?.installed ?? null;
  const loadWaits = installedCore !== null && (status?.idle === false || reloadHeld() || workOnScreen());
  useEffect(() => {
    if (!installedCore || busy || recovery !== "none") return;
    let attempting = false;
    let done = false;
    const wait = window.setInterval(() => void start(), 2_000);
    async function start() {
      if (attempting || done) return;
      attempting = true;
      try {
        const outcome = await autoLoadInstalledCore(
          installedCore as string,
          (version) => run(false, version),
          () => readUpdateStatus(new AbortController().signal),
        );
        done = outcome !== "held" && outcome !== "elsewhere";
      } catch {
        // the status could not be read: ask again with the next round
      } finally {
        attempting = false;
        if (done) window.clearInterval(wait);
      }
    }
    void start();
    return () => {
      done = true;
      window.clearInterval(wait);
    };
  }, [installedCore, busy, recovery, run]);
  // The plan is read when the pane first opens, and again when the news it was read for changed.
  const wanted = useRef(false);
  const supported = status?.supported === true;
  // Whether this installation can update at all is part of it: a pane opened before that answer reads the plan after.
  const news = `${supported}|${status?.latest ?? ""}|${plan?.core ?? ""}|${JSON.stringify(plan?.plugins ?? {})}`;
  const readNews = useRef(news);
  const { mutate: readPlan, isPending: readingPlan } = preview;
  const openedPane = useCallback(() => {
    wanted.current = true;
    if (supported && !previewPlan && !readingPlan) readPlan();
  }, [supported, previewPlan, readingPlan, readPlan]);
  // A closed pane asks the server nothing: a plan read is server work, and server work holds back an automatic
  // update that is counting down. The plan it had is old news then, and the next opening reads it again.
  const closedPane = useCallback(() => {
    wanted.current = false;
  }, []);
  useEffect(() => {
    if (readNews.current === news) return;
    readNews.current = news;
    if (!wanted.current) setPreviewPlan(undefined);
    else if (supported) readPlan();
  }, [news, supported, readPlan]);
  // The head's own steps while this window updates; while the server applies on its own it reports none, so the
  // parts it is changing show as running together.
  const segments: ProgressSegment[] =
    steps.length > 0
      ? steps.map(({ id, label, state }) => ({ id, label, state }))
      : phase === null && plan?.phase === "applying"
        ? partSegments(view.parts)
        : [];
  const installed = status?.installed_at ? new Date(status.installed_at) : null;
  const installedDate = installed && !Number.isNaN(installed.getTime()) ? zoneDateTime(installed) : null;
  const canUpdate = status?.supported && !busy && recovery === "none" && !installedCore;
  // The update button is there only when a click would change something, or while that is being found out.
  // What a click installs can't be found out: the plan was not read, or the settings that name the channel were not.
  const targetUnknown = preview.isError || (config.isError && !channelKnown);
  const offersUpdate = canUpdate && (preview.isPending || aim === null ? !targetUnknown : aim.changes);
  // Many plugin updates are one line that opens, so the headline and the button stay in view.
  const pluginRows = view.rows.filter((row) => row.id.startsWith("plugin:"));
  const folded = pluginRows.length > 3;
  const shownRows = folded ? view.rows.filter((row) => !row.id.startsWith("plugin:")) : view.rows;
  const canLoad = installedCore !== null && !busy && recovery === "none";
  const desktop = status?.desktop?.behind ? status.desktop : null;
  const canUpdateDesktop = desktop !== null && !busy && !desktopUpdate.isPending && !desktopUpdate.isSuccess;
  const manualRestart = Boolean(desktopTarget && countdown.manual && !desktopUpdate.isSuccess);
  // One headline: the pane's title and the footer icon's name say the overall state in plain words.
  const label = manualRestart ? t("updates.desktopRestartRequired") : view.headline;
  const planTimedOut = preview.error instanceof DOMException && preview.error.name === "TimeoutError";
  const planProblem = preview.isError
    ? planTimedOut
      ? t("updates.target.timeout")
      : preview.error instanceof Error
        ? preview.error.message
        : ""
    : config.isError
      ? config.error.message
      : null;
  const footer = (
    <FooterItem
      label={label}
      state={view.tone}
      icon={busy || desktopUpdate.isPending ? LoaderCircle : Download}
      className={
        (view.available || desktop) && !problem ? "animate-pulse text-bad" : view.allCurrent ? "text-ok" : undefined
      }
      disabled={busy}
      heading="h2"
      openRequest={openRequest}
      actions={
        // The lead is what the pane is for: finish a pending update, else install one; checking again is an icon.
        <>
          {recovery === "verify" && (
            <PaneAction icon={RotateCcw} disabled={busy} onClick={() => void run(true)}>
              {t("updates.verify")}
            </PaneAction>
          )}
          {canLoad && (
            <PaneAction icon={RotateCcw} onClick={() => void run(false, installedCore)}>
              {t("updates.loadInstalled", { version: installedCore })}
            </PaneAction>
          )}
          {canUpdateDesktop && (
            <PaneAction
              icon={manualRestart ? RotateCcw : Download}
              onClick={() => {
                countdown.cancel();
                runDesktopUpdate(false);
              }}
            >
              {t(manualRestart ? "updates.desktopRestartAction" : "updates.desktopAction")}
            </PaneAction>
          )}
          {offersUpdate && (
            // Beside automatic updates the click is an option, drawn quietly; where a person has to act it leads.
            <PaneAction
              icon={Download}
              ghost={view.automatic}
              disabled={preview.isPending || !aim?.changes}
              onClick={install}
            >
              {aim && !preview.isPending ? aim.label : t("updates.action.reading")}
            </PaneAction>
          )}
          {!busy && (
            <PaneAction
              icon={RefreshCw}
              spinning={check.isPending}
              refreshFailed={check.isError}
              disabled={check.isPending}
              onClick={() => runCheck()}
            >
              {t("updates.check")}
            </PaneAction>
          )}
        </>
      }
    >
      <div className="space-y-2 px-1.5 pb-1.5">
        <OnOpen run={openedPane} closed={closedPane} />
        {/* One live region for the pane: a check result is announced once, not once per line. */}
        <div role="status" className="space-y-2">
          {installedCore && status && (
            <div>
              <p>
                {busy
                  ? t("updates.loadingInstalled", { version: installedCore })
                  : t("updates.installedNotLoaded", { running: status.current })}
              </p>
              {loadWaits && !busy && <p className="text-xs text-muted-foreground">{t("updates.loadInstalledLater")}</p>}
            </div>
          )}
          {shownRows.map((row) => (
            <div key={row.id} className="flex items-start gap-2">
              {row.busy && <LoaderCircle aria-hidden className="mt-0.5 size-3.5 shrink-0 animate-spin" />}
              <div className="min-w-0">
                <p
                  role={row.alert ? "alert" : undefined}
                  className={cn("break-words", row.tone === "bad" && "text-bad")}
                >
                  {row.text}
                </p>
                {row.detail && <p className="break-words text-muted-foreground">{row.detail}</p>}
                {(row.unpin || row.keep || row.refresh) && (
                  <div data-row-actions="">
                    {row.unpin && <PluginUnpin name={row.unpin} />}
                    {row.keep && <PluginKeep name={row.keep} undo />}
                    {row.refresh && <PluginRefresh name={row.refresh} />}
                  </div>
                )}
                {row.logs && <UpdateLogs />}
              </div>
            </div>
          ))}
          {folded && (
            <details>
              <summary className="cursor-pointer pointer-coarse:py-3">
                {t("updates.pluginsMany", { count: pluginRows.length })}
              </summary>
              <ul aria-label={t("updates.pluginsMany", { count: pluginRows.length })} className="mt-1">
                {pluginRows.map((row) => (
                  <li key={row.id} className="break-words">
                    {row.text}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {desktop && status && (
            <div>
              {/* The headline already says it when the desktop app is the only thing behind. */}
              {(desktopUpdate.isSuccess || view.kind !== "desktop" || manualRestart) && (
                <p className="text-bad">
                  {desktopUpdate.isSuccess
                    ? t("updates.desktopStarted")
                    : t("updates.desktopBehind", { app: desktop.version ?? "", version: status.current })}
                </p>
              )}
              {!desktopUpdate.isSuccess && (
                <p className="text-xs text-muted-foreground">
                  {t(manualRestart ? "updates.desktopRestartManual" : "updates.desktopHow")}
                </p>
              )}
              {desktop.waits_for && !desktopUpdate.isSuccess && (
                <p className="text-xs text-muted-foreground">
                  {desktop.waits_for}
                  {desktop.next_try_at &&
                    ` ${t("updates.desktopNextTry", {
                      time: whenText(new Date(desktop.next_try_at), new Date()),
                    })}`}
                </p>
              )}
              {desktopUpdate.error && (
                <p role="alert" className="text-bad">
                  {desktopUpdate.error.message}
                </p>
              )}
            </div>
          )}
        </div>
        {canUpdate && (
          <details
            open={previewOpen}
            onToggle={(event) => {
              const { open } = event.currentTarget;
              setPreviewOpen(open);
              if (open && !preview.isPending && !previewPlan) preview.mutate();
            }}
          >
            <summary className="cursor-pointer pointer-coarse:py-3">{t("updates.plan.details")}</summary>
            {/* Facts the pane already has, so the details never open onto a bare wait. */}
            <ul aria-label={t("updates.plan.facts")} className="mt-1 text-xs text-muted-foreground">
              {view.facts.map((fact) => (
                <li key={fact} className="break-words">
                  {fact}
                </li>
              ))}
            </ul>
            {/* Waiting for the plan, or not getting it, is said once: above the button, never here as well. */}
            {previewPlan && aim && !preview.isPending && (
              <UpdatePlanDetails
                plan={previewPlan}
                target={aim}
                desktop={includeDesktop}
                onDesktop={setIncludeDesktop}
                onChoice={() => preview.mutate()}
              />
            )}
          </details>
        )}
        <Progress label={t("updates.progress")} segments={segments} />
        <div className="text-xs text-muted-foreground">
          {view.lastChecked && <p>{view.lastChecked}</p>}
          {installedDate && <p>{t("updates.installedDate", { date: installedDate })}</p>}
          {status?.reason && <p>{status.reason}</p>}
        </div>
        <PaneChannel channel={channelKnown ? (channel ?? "stable") : null} leftOut={previewPlan?.left_out} />
        <AutoUpdateToggle />
        {/* The line above the button names exactly what a click installs, from the same plan as the details. */}
        {canUpdate && (
          <div data-update-target="" aria-live="polite" className="pt-1">
            {preview.isPending || (!aim && !targetUnknown) ? (
              <p className="text-muted-foreground">{t("updates.target.reading")}</p>
            ) : aim ? (
              aim.changes && (
                <>
                  <p className="break-words">{aim.line}.</p>
                  {view.ready && aim.core && aim.core !== view.ready && (
                    <p className="break-words">{t("updates.target.notReady", { core: aim.core, ready: view.ready })}</p>
                  )}
                  {view.kind === "auto-failed" && (
                    <p className="text-muted-foreground">{t("updates.target.retries")}</p>
                  )}
                  {aim.unchecked && (
                    <p className="break-words text-muted-foreground">
                      {/* Why automatic updates hold it stands above already; then only what the click asks. */}
                      {!view.waitingWhy && `${t("updates.target.unchecked", { version: aim.unchecked })}. `}
                      {t("updates.target.uncheckedAuto")}
                    </p>
                  )}
                </>
              )
            ) : view.kind === "unknown" ? null : (
              // While no check gets through, the headline and its reason already say why nothing can be named.
              // The container announces it (`aria-live`): no alert role of its own, or it would be said twice.
              <p className="break-words">
                {t("updates.target.unread")}
                {": "}
                {planProblem} {t("updates.target.retry")}
              </p>
            )}
          </div>
        )}
        {(canLoad || offersUpdate) && <PendingRestartPreview conditional={offersUpdate && !canLoad} />}
        {check.isError && (
          <p role="alert" className="text-bad">
            {t("updates.checkFailed")} {check.error.message}
          </p>
        )}
      </div>
    </FooterItem>
  );
  const countdownPlace = useNoticePlace(countdown.seconds !== null);
  return (
    <>
      {countdown.seconds !== null && (
        <section
          aria-label={t("updates.desktopRestartTitle")}
          style={countdownPlace}
          className="fixed top-16 right-4 z-[calc(var(--layer-modal,60)_+_10)] w-[min(24rem,calc(var(--hz-viewport-width,100vw)_-_2rem))] space-y-2 rounded-xl border border-foreground/20 bg-background p-4 text-sm text-foreground shadow-lg"
        >
          <h2 className="font-medium">{t("updates.desktopRestartTitle")}</h2>
          <p role="timer">{t("updates.desktopRestartCountdown", { seconds: countdown.seconds })}</p>
          <Button size="sm" variant="outline" onClick={countdown.cancel}>
            {t("updates.desktopRestartCancel")}
          </Button>
        </section>
      )}
      {footer}
    </>
  );
}
