// The files of the folder the Heinzels share: who changed which and when, and how it was before with one press.
import { RotateCcw } from "lucide-react";
import { Empty, Loaded } from "@/components/common";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { when } from "@/heinzel/page/when";
import { t } from "@/i18n";
import { type FileChange, useBringBackFile, useFileChanges } from "./queries";

const whoOf = ({ who }: FileChange) =>
  [...new Set(who.map(({ heinzel }) => heinzel))].join(", ") || t("files.somebody");

export function Files() {
  const query = useFileChanges();
  const back = useBringBackFile();
  const brought = query.data?.changes.find(({ number }) => number === back.variables)?.path;
  return (
    <Loaded query={query}>
      {({ changes }) =>
        changes.length === 0 ? (
          <Empty text={t("files.none")} />
        ) : (
          <div className="flex flex-col gap-2">
            {/* It has room of its own from the beginning, so that nothing moves when it speaks. */}
            <p role={back.isError ? "alert" : "status"} className="min-h-5 text-sm">
              {back.isError
                ? t("notes.failed", { reason: reasonOf(back.error) })
                : back.isSuccess && brought && t("files.back", { path: brought })}
            </p>
            <ul className="divide-y divide-border">
              {changes.map((one) => (
                <li key={one.number} className="flex items-center gap-2 py-1.5">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium [overflow-wrap:anywhere]">{one.path}</p>
                    <p className="text-xs text-muted-foreground">
                      {t("files.line", { what: t(`files.${one.what}`), who: whoOf(one), when: when(one.at) ?? "" })}
                    </p>
                  </div>
                  {one.can_restore && (
                    <Button
                      type="button"
                      variant="ghost"
                      data-pane-action
                      disabled={back.isPending}
                      aria-label={t("files.bringBackIt", { path: one.path })}
                      onClick={() => back.mutate(one.number)}
                      className="shrink-0"
                    >
                      <RotateCcw aria-hidden />
                      {t("files.bringBack")}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )
      }
    </Loaded>
  );
}
