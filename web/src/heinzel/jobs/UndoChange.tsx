// Undo of one change (ADR 0194): one press, on the Heinzel's page and below the answer in which it changed itself. When
// later changes of the same thing would go too, or it is not any more what this change made it, the press waits for a
// second one: the later changes are named, and what will stand then.
import { Undo2 } from "lucide-react";
import { useRef, useState } from "react";
import { useThere } from "@/api/there";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { type HeinzelChange, useUndoChange } from "./changes";
import { Part } from "./JobAsk";
import { lines, seen } from "./words";

export function UndoChange({
  sessionId,
  change,
  onUndone,
  restored,
}: {
  sessionId: string;
  change: HeinzelChange;
  /** Where the keyboard goes, for a place that says itself that it was taken back. */
  onUndone?: () => void;
  /** In a chat the restored task has no row of its own. */
  restored?: string | undefined;
}) {
  const undo = useUndoChange(sessionId);
  const [asking, setAsking] = useState(false);
  const place = useThere(sessionId)?.workspace;
  const back = useRef<HTMLElement>(null);
  const done = useRef<HTMLParagraphElement>(null);
  const press = () =>
    undo.mutate(change, {
      // The button goes away with the change: the keyboard stays where it was.
      onSuccess: onUndone ?? (() => requestAnimationFrame(() => done.current?.focus())),
      onSettled: () => setAsking(false),
    });
  if (change.undone)
    return (
      <p ref={done} role="status" tabIndex={-1} className="text-xs text-muted-foreground outline-none">
        {t("changes.undone")}
        {restored && <span className="block [overflow-wrap:anywhere]">{seen(restored)}</span>}
      </p>
    );
  if (place) return <p className="text-xs text-muted-foreground">{t("there.undo", { place })}</p>;
  if (!change.undo)
    return change.no_undo ? (
      <p className="text-xs text-muted-foreground">{t("changes.no", { reason: change.no_undo })}</p>
    ) : null;
  const { also, result } = change.undo;
  const left = new Map(change.parts.map(({ what, now }) => [what, now]));
  const more = also.length > 0 || result.some(({ what, was }) => left.get(what) !== was);
  return (
    <>
      <div data-row-actions="" className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          data-pane-action
          disabled={undo.isPending}
          aria-label={t("changes.undoLabel", { line: seen(change.line) })}
          onClick={(event) => {
            back.current = event.currentTarget;
            undo.reset();
            if (more) setAsking(true);
            else press();
          }}
        >
          <Undo2 aria-hidden />
          {t(undo.isPending ? "changes.undoing" : "changes.undo")}
        </Button>
        {undo.isError && (
          <p role="alert" className="text-sm">
            {t("changes.failed", { reason: reasonOf(undo.error) })}
          </p>
        )}
      </div>
      {asking && (
        <ConfirmDialog
          title={t(also.length > 0 ? "changes.also.title" : "changes.since.title")}
          confirm={t(also.length > 0 ? "changes.also.yes" : "changes.undo")}
          cancel={t("changes.also.no")}
          opener={back}
          busy={undo.isPending}
          onCancel={() => setAsking(false)}
          onConfirm={press}
        >
          <p>{t(also.length > 0 ? "changes.also.means" : "changes.since.means")}</p>
          {also.length > 0 && (
            <ul className="flex list-disc flex-col gap-1 pl-5">
              {also.map((one) => (
                <li key={one.change_id} className="[overflow-wrap:anywhere]">
                  {seen(one.line)}
                </li>
              ))}
            </ul>
          )}
          {result.length > 0 && (
            <div className="flex flex-col gap-2">
              <p>{t("changes.then")}</p>
              {result.map(({ what, was, now }) => (
                <Part
                  key={what}
                  label={t(`changes.part.${what}`)}
                  now={lines(now) || t("changes.nothing")}
                  before={lines(was) || t("changes.nothing")}
                />
              ))}
            </div>
          )}
        </ConfirmDialog>
      )}
    </>
  );
}
