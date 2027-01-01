// One bar at the bottom of Settings for every change that waits for a restart, on any settings page: one sentence
// naming them, Restart now (one batch write, then one restart) and Discard.
import { useEffect, useState } from "react";
import { useConfig, usePluginsPending, useSetSettings } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { RestartAndApply } from "@/features/runtime/lifecycle/RestartAndApply";
import { t } from "@/i18n";
import { useWorkspaces } from "@/workspaces/workspaces";
import { batchOf, type PendingSetting, pendingSettings, usePendingSettings } from "./pendingSettings";
import { inWords, PAGES, settingPage } from "./settingsSections";

const names = new Intl.ListFormat("en");

/** "Log level changed.", "Drafts and Failed runs changed.": what waits for the restart, by name. */
export const pendingSentence = (changes: PendingSetting[], plugins = false) =>
  t("settings.pending.changed", {
    names: names.format([
      ...changes.map((change) => change.title),
      ...(plugins ? [t("settings.pending.plugins")] : []),
    ]),
  });

function PendingSettingLine({ change }: { change: PendingSetting }) {
  const split = change.key.lastIndexOf(".");
  const section = change.key.slice(0, split);
  const key = change.key.slice(split + 1);
  const destination = change.destination || settingPage(section, key, PAGES)?.title || inWords(section);
  const expected = change.expected?.value;
  const direction =
    change.text === null
      ? t("settings.pending.reset")
      : typeof expected === "boolean"
        ? t(expected ? "settings.pending.turnOn" : "settings.pending.turnOff")
        : null;
  return (
    <div className="min-w-0">
      <p>{change.title}</p>
      <p className="text-xs text-muted-foreground">{direction ? `${destination} · ${direction}` : destination}</p>
    </div>
  );
}

export function PendingSettingNames({
  changes,
  removable = false,
  saving = false,
}: {
  changes: readonly PendingSetting[];
  removable?: boolean;
  saving?: boolean;
}) {
  return (
    <ul className="divide-y divide-border">
      {changes.map((change) => (
        <li key={change.key} className="flex items-center justify-between gap-2 py-1.5">
          <PendingSettingLine change={change} />
          {removable && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="pointer-coarse:min-h-11 pointer-coarse:min-w-11"
              disabled={saving}
              aria-label={t("settings.pending.remove", { title: change.title })}
              onClick={() => pendingSettings.unstage(change.key)}
            >
              {t("settings.pending.discard")}
            </Button>
          )}
        </li>
      ))}
    </ul>
  );
}

/** A restart requested from an update, plugin operation or the Web server can carry the same pending batch. */
export function PendingRestartPreview({
  workspace,
  conditional = false,
  reviewed,
}: {
  workspace?: string;
  conditional?: boolean;
  reviewed?: readonly PendingSetting[];
}) {
  const pending = usePendingSettings();
  const changes = reviewed ?? pending.changes;
  const data = useWorkspaces({ follow: false, enabled: !workspace && changes.length > 0 }).data;
  if (changes.length === 0) return null;
  const target = workspace || data?.name?.trim() || t("settings.scope.workspace");
  return (
    <div className="rounded-lg bg-muted p-3">
      <p className="font-medium">
        {t(conditional ? "settings.pending.ifRestarted" : "settings.pending.target", { workspace: target })}
      </p>
      <PendingSettingNames changes={changes} />
    </div>
  );
}

type Props = {
  workspace?: string;
  /** Each new number restarts at once (Restart now when closing). */
  start?: number;
  onApplied?: () => void;
  /** The close question is up: it asks about the same changes, so the bar stands aside. */
  hidden?: boolean;
  /** Loads the page again after a restart that also loaded changed plugins. */
  reload?: () => void;
};

export function SettingsRestartBar({
  workspace = t("settings.scope.workspace"),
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
  const sentence = count > 0 ? pendingSentence(changes, plugins) : "";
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
            <div className="min-w-0">
              <p className="text-ui font-medium" aria-hidden>
                {sentence}
              </p>
              <p className="text-ui-sm text-muted-foreground">{t("settings.pending.restartTarget", { workspace })}</p>
              {!saved && (
                <details className="mt-1 text-ui-sm">
                  <summary className="cursor-pointer font-medium pointer-coarse:min-h-11 pointer-coarse:py-3">
                    {t("settings.pending.review")}
                  </summary>
                  <PendingSettingNames changes={changes} removable saving={saving} />
                </details>
              )}
            </div>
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
