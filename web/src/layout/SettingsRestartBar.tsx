// One bar at the bottom of Settings for every change that waits for a restart, on any settings page: one sentence
// naming them, Restart now (one batch write, then one restart) and Discard.
import { useEffect, useState } from "react";
import { useConfig, usePluginsPending, useSetSettings } from "@/api/queries";
import { RestartAndApply } from "@/features/runtime/lifecycle/RestartAndApply";
import { t } from "@/i18n";
import { batchOf, type PendingSetting, pendingSettings, usePendingSettings } from "./pendingSettings";

const names = new Intl.ListFormat("en");

/** "Log level changed.", "Drafts and Failed runs changed.": what waits for the restart, by name. */
export const pendingSentence = (changes: PendingSetting[], plugins = false) =>
  t("settings.pending.changed", {
    names: names.format([
      ...changes.map((change) => change.title),
      ...(plugins ? [t("settings.pending.plugins")] : []),
    ]),
  });

type Props = {
  /** Each new number restarts at once (Restart now when closing). */
  start?: number;
  onApplied?: () => void;
  /** The close question is up: it asks about the same changes, so the bar stands aside. */
  hidden?: boolean;
  /** Loads the page again after a restart that also loaded changed plugins. */
  reload?: () => void;
};

export function SettingsRestartBar({
  start,
  onApplied,
  hidden = false,
  reload = () => window.location.reload(),
}: Props) {
  const { changes, saving, saved } = usePendingSettings();
  const config = useConfig();
  const write = useSetSettings();
  const [done, setDone] = useState(false);
  const plugins = (usePluginsPending().data?.changes.length ?? 0) > 0;
  // Pages that are not open still have pending changes: the dialog watches every server value for them.
  useEffect(() => {
    for (const setting of config.data?.settings ?? []) {
      const key = `${setting.section}.${setting.key}`;
      if (setting.source === "env") pendingSettings.drop(key);
      else pendingSettings.observe(key, JSON.stringify(setting.value ?? null));
    }
  }, [config.data]);
  useEffect(() => {
    if (changes.length > 0) setDone(false);
  }, [changes.length]);
  const save = () => pendingSettings.save((all) => write.mutateAsync(batchOf(all)));
  const count = changes.length;
  const sentence = count > 0 ? `${pendingSentence(changes, plugins)} ${t("settings.pending.restartToApply")}` : "";
  const applied = count === 0 && done;
  return (
    <>
      {applied && <hr className="shrink-0 border-border" />}
      {/* Always mounted, so a screen reader hears the change, including the first one; shown once it is done. */}
      <p
        aria-live="polite"
        aria-atomic="true"
        data-settings-restart-live=""
        className={applied ? "shrink-0 bg-popover px-5 py-3 text-sm max-sm:px-4" : "sr-only"}
      >
        {applied ? t("settings.pending.applied") : sentence}
      </p>
      {count > 0 && !hidden && <hr className="shrink-0 border-border" />}
      {count > 0 && (
        <section
          aria-label={sentence}
          data-settings-restart-bar=""
          hidden={hidden}
          className="max-h-[50%] shrink-0 overflow-y-auto bg-popover px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] max-sm:px-4"
        >
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <p className="min-w-0 text-ui font-medium" aria-hidden>
              {sentence}
            </p>
            <div className="ml-auto min-w-0 max-sm:ml-0 max-sm:w-full">
              <RestartAndApply
                changes={changes.map((change) => change.title)}
                // Secret values are excluded: the backend never exposes them in its loaded-settings proof.
                settings={changes.flatMap((change) => (change.expected ? [change.expected] : []))}
                preserve={async () => {
                  await save();
                  return true;
                }}
                onUnsupported={save}
                deferredMessage={t("settings.pending.deferred")}
                onApplied={() => {
                  pendingSettings.applied();
                  setDone(true);
                  onApplied?.();
                  // New plugins bring their own views: only a fresh page has them.
                  if (plugins) reload();
                }}
                cancel={{
                  label: t("settings.pending.discard"),
                  disabled: saving,
                  // Written already: there is nothing left to discard.
                  hidden: saved,
                  onClick: () => pendingSettings.discard(),
                }}
                start={start}
                direct
                bare
              />
            </div>
          </div>
        </section>
      )}
    </>
  );
}
