// Before the first suggestion: who gets them. It names the trackers that take new issues, chooses none by itself, and
// goes on to pointing once one is chosen (ADR 0141). Where none is installed it says so and leads to those to add.
import { ChevronRight, Loader2, Puzzle, Settings, X } from "lucide-react";
import { useEffect, useId } from "react";
import { usePointAnswer, useSetSetting } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { Pane } from "./Pane";

export function Ask({
  onReady,
  onClose,
}: Readonly<{
  /** A tracker takes them now: chosen here, or meanwhile in Settings. */
  onReady: () => void;
  onClose: () => void;
}>) {
  const titleId = useId();
  const goes = usePointAnswer().data;
  const save = useSetSetting();
  const ready = goes?.ready === true;
  useEffect(() => {
    if (ready) onReady();
  }, [ready, onReady]);
  const choices = goes?.choices ?? []; // an older hz names none
  const page = goes?.settings;
  // Saved and still nobody takes it, as when the environment names another one: say why instead of nothing.
  const still = save.isSuccess && !ready && choices.length > 0 ? goes?.reason : null;
  const problem = save.error?.message ?? still ?? goes?.unusable;
  return (
    <Pane own titleId={titleId} onClose={onClose} className="w-[min(30rem,100%)]">
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border pr-2 pl-4">
        <h2 id={titleId} className="min-w-0 truncate text-ui font-medium">
          {t("point.ask")}
        </h2>
        <div data-pane-chrome="" className="ml-auto">
          <PaneAction ghost icon={X} onClick={onClose}>
            {t("point.dismiss")}
          </PaneAction>
        </div>
      </header>
      <div className="flex min-h-0 flex-col gap-3 overflow-y-auto p-4 text-sm">
        {problem && (
          <p role="alert" className="text-bad">
            {problem}
          </p>
        )}
        {choices.length > 0 ? (
          <>
            <p>{t("point.ask.once")}</p>
            <ul aria-labelledby={titleId} className="flex flex-col gap-2">
              {choices.map(({ name, label }) => (
                <li key={name}>
                  <Button
                    variant="outline"
                    disabled={save.isPending}
                    onClick={() => save.mutate({ key: "suggest.tracker", value: name })}
                    className="h-auto min-h-11 w-full justify-between gap-3 whitespace-normal px-3 py-2 text-left text-ui"
                  >
                    <span className="min-w-0 break-words">{label}</span>
                    {save.isPending && save.variables.value === name ? (
                      <Loader2 aria-hidden className="motion-safe:animate-spin" />
                    ) : (
                      <ChevronRight aria-hidden className="text-muted-foreground" />
                    )}
                  </Button>
                </li>
              ))}
            </ul>
            <p className="text-muted-foreground">{t("point.ask.later")}</p>
          </>
        ) : (
          <p>{page === "plugins" ? t("point.ask.none") : goes?.reason}</p>
        )}
      </div>
      {choices.length === 0 && page && (
        <PaneActions words="all" align="end" className="mt-0 shrink-0 p-3">
          <PaneAction
            key="settings"
            icon={page === "plugins" ? Puzzle : Settings}
            to={page === "plugins" ? "?settings=plugins&plugins=discover" : `?settings=${page}`}
            onClick={onClose}
          >
            {goes.tracker
              ? t("point.setup", { tracker: goes.tracker })
              : t(page === "plugins" ? "point.ask.plugins" : "point.list.settings")}
          </PaneAction>
        </PaneActions>
      )}
    </Pane>
  );
}
