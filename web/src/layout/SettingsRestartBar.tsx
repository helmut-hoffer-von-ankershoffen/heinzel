// One bar at the bottom of Settings for every change that waits for a restart, on any settings page: how many,
// Review (the list, each with Undo), Restart and apply (one batch write, then one restart) and Discard.
import { Undo2 } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { useConfig, useSetSettings } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { RestartAndApply } from "@/features/runtime/lifecycle/RestartAndApply";
import { t } from "@/i18n";
import { batchOf, type PendingSetting, pendingSettings, usePendingSettings } from "./pendingSettings";

/** "1 change needs a restart", "3 changes need a restart". */
export const pendingCount = (count: number) =>
  count === 1 ? t("settings.pending.one") : t("settings.pending.many", { count });

function shown(change: PendingSetting): string {
  if (change.expected === null) return t("settings.pending.secret");
  if (change.value === null) return t("settings.pending.default");
  if (change.value === true) return t("settings.pending.on");
  if (change.value === false) return t("settings.pending.off");
  if (Array.isArray(change.value)) return change.value.map(String).join(", ");
  if (typeof change.value === "object") return JSON.stringify(change.value);
  return String(change.value);
}

type Props = {
  /** Each new number restarts at once (Restart now when closing). */
  start?: number;
  onApplied?: () => void;
};

export function SettingsRestartBar({ start, onApplied }: Props) {
  const { changes, saving } = usePendingSettings();
  const config = useConfig();
  const write = useSetSettings();
  const [reviewing, setReviewing] = useState(false);
  const [done, setDone] = useState(false);
  const listId = useId();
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
    else setReviewing(false);
  }, [changes.length]);
  const save = () => pendingSettings.save((all) => write.mutateAsync(batchOf(all)));
  const count = changes.length;
  return (
    <>
      {/* Always mounted, so a screen reader hears the count change, including the first change. */}
      <p aria-live="polite" aria-atomic="true" data-settings-restart-live="" className="sr-only">
        {count > 0 ? pendingCount(count) : done ? t("settings.pending.applied") : ""}
      </p>
      {count > 0 && <hr className="shrink-0 border-border" />}
      {count > 0 && (
        <section
          aria-label={pendingCount(count)}
          data-settings-restart-bar=""
          className="max-h-[50%] shrink-0 overflow-y-auto bg-popover px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] max-sm:px-4"
        >
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <p className="text-ui font-medium" aria-hidden>
              {pendingCount(count)}
            </p>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              aria-expanded={reviewing}
              aria-controls={listId}
              onClick={() => setReviewing((open) => !open)}
            >
              {t("settings.pending.review")}
            </Button>
            {/* The confirmation opens under the actions: it takes the bar's whole width then. */}
            <div className="ml-auto min-w-0 max-sm:ml-0 max-sm:w-full has-[[role=alertdialog]]:basis-full">
              <RestartAndApply
                target="hz ui"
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
                }}
                cancel={{
                  label: t("settings.pending.discard"),
                  disabled: saving,
                  onClick: () => pendingSettings.discard(),
                }}
                start={start}
                bare
              />
            </div>
          </div>
          {write.error && (
            <p role="alert" className="mt-2 text-xs text-bad">
              {write.error.message}
            </p>
          )}
          {reviewing && (
            <ul id={listId} aria-label={t("settings.pending.list")} className="mt-2 space-y-1 text-sm">
              {changes.map((change) => (
                <li key={change.key} className="flex min-w-0 items-center gap-2">
                  <span className="min-w-0 flex-1 truncate" title={`${change.title}: ${shown(change)}`}>
                    <span className="text-foreground">{change.title}</span>
                    <span className="text-muted-foreground">: {shown(change)}</span>
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={saving}
                    aria-label={t("settings.pending.undoOne", { title: change.title })}
                    onClick={() => pendingSettings.unstage(change.key)}
                  >
                    <Undo2 aria-hidden />
                    {t("settings.pending.undo")}
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </>
  );
}
