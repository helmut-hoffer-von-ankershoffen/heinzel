// The folders one Heinzel was given, on its page: what it may do in each, and the press that takes it back.
import { Folder } from "lucide-react";
import { useId, useRef } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { placeOf, useChangeFolders, useFolderMachine, useGivenFolders } from "./folders";
import { LookOrChange } from "./LookOrChange";

export function GivenFolders({ sessionId, name }: { readonly sessionId: string; readonly name: string }) {
  const folders = useGivenFolders(sessionId);
  const machine = useFolderMachine(sessionId);
  const change = useChangeFolders(sessionId);
  const id = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const asked = change.isPending ? change.variables : undefined;
  // The last one taken back leaves a line behind, so that one hears that it is gone.
  const taken = change.data && change.variables?.does === "take-folder" ? change.variables.path : "";
  if (folders.length === 0 && !taken) return null;
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2">
      <h3 id={id} ref={heading} tabIndex={-1} className="text-sm font-medium outline-none">
        {t("folders.title", { name })}
      </h3>
      {folders.length > 0 && (
        <ul className="flex flex-col gap-3">
          {folders.map((folder) => {
            const here = asked?.path === folder.path ? asked : undefined;
            const label = `${id}-${folder.path}`;
            return (
              <li key={folder.path} className="flex flex-col gap-2 rounded-lg border border-border p-3">
                <div className="flex items-center gap-3">
                  <Folder aria-hidden className="size-5 shrink-0 text-icon" />
                  <div className="min-w-0 flex-1">
                    <p id={label} className="truncate font-medium text-sm">
                      {folder.name}
                    </p>
                    <p className="truncate text-muted-foreground text-xs" title={folder.path}>
                      {placeOf(folder.path)}
                    </p>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    className="shrink-0 pointer-coarse:h-11"
                    aria-label={t("folders.takeBackName", { folder: folder.name })}
                    disabled={change.isPending}
                    onClick={() =>
                      change.mutate(
                        { does: "take-folder", path: folder.path },
                        { onSuccess: () => heading.current?.focus() },
                      )
                    }
                  >
                    {t("folders.takeBack")}
                  </Button>
                </div>
                {folder.history && <p className="text-xs">{t("folders.history", { name })}</p>}
                {folder.why ? (
                  <p className="text-xs">{folder.why}</p>
                ) : (
                  <LookOrChange
                    legend=""
                    labelledBy={label}
                    change={folder.change}
                    asked={here?.does === "give-folder" ? here.change : null}
                    onChoose={(may) => change.mutate({ does: "give-folder", path: folder.path, change: may })}
                  />
                )}
              </li>
            );
          })}
        </ul>
      )}
      <p role="status" className="text-muted-foreground text-xs empty:hidden">
        {change.isError
          ? change.error.message || t("folders.failed")
          : taken
            ? t("folders.taken", { name })
            : machine && t("folders.where", { machine })}
      </p>
    </section>
  );
}
