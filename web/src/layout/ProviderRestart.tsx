import {
  type ExpectedSetting,
  RestartApplyError,
  type RestartObservation,
  restartAndApply,
  resumeRestartAndApply,
} from "@/features/runtime/lifecycle/controller";
import { t } from "@/i18n";
import { requestDrivenOperation } from "@/lib/operationRun";
import { pendingSettings, savePendingSettings } from "./pendingSettings";
import { PendingRestartPreview } from "./SettingsRestartBar";

/** Provider controls can restart after a switch, a retry, or an explicit restart press. */
export async function restartForProvider(
  provider: string,
  settings: ExpectedSetting[],
  signal: AbortSignal,
  onRestarted: () => Promise<unknown>,
) {
  signal.throwIfAborted();
  const { changes } = pendingSettings.get();
  if (changes.length === 0) {
    await restartAndApply({ confirmed: true, settings }, { signal, carriedWork: false });
    await onRestarted();
    return;
  }

  const title = t("lifecycle.question");
  const carriedWork = {
    async save() {
      const current = pendingSettings.get();
      if (current.changes !== changes || current.saving) throw new Error(t("settings.pending.reviewAgain"));
      await savePendingSettings();
    },
    done() {
      const current = pendingSettings.get();
      if (current.saved && current.changes === changes) pendingSettings.applied();
    },
  };
  let observation: RestartObservation | undefined;
  const opened = requestDrivenOperation(
    { path: "/restart", method: "POST", query: {}, command: "", summary: title, read_only: false, show_command: false },
    {
      consent: [provider, t("lifecycle.pageStays")],
      details: <PendingRestartPreview reviewed={changes} />,
      action: t("contrib.toggle.restart"),
      runningTitle: t("lifecycle.restarting"),
      running: t("lifecycle.restarting"),
      doneTitle: t("settings.pending.applied"),
      run: async () => {
        try {
          if (observation) await resumeRestartAndApply(observation, { carriedWork });
          else {
            const providerKeys = new Set(settings.map(({ section, key }) => `${section}.${key}`));
            if (changes.some(({ key }) => providerKeys.has(key))) throw new Error(t("settings.pending.overlap"));
            const waiting = changes.flatMap((change) => (change.expected ? [change.expected] : []));
            await restartAndApply({ confirmed: true, settings: [...settings, ...waiting] }, { carriedWork });
          }
        } catch (error) {
          observation = error instanceof RestartApplyError && error.kind !== "stale" ? error.observation : undefined;
          throw error;
        }
        await onRestarted();
      },
    },
  );
  if (!opened) throw new Error(t("pluginsPending.finishChange"));
}
