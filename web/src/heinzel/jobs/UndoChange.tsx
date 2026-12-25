// Undo of one change (ADR 0194): one press, on the Heinzel's page and below the answer in which it changed itself. When
// later changes of the same thing would go too, or it is not any more what this change made it, the press waits for a
// second one: the later changes are named, and what will stand then.
import { Undo2 } from "lucide-react";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { t } from "@/i18n";
import { type HeinzelChange, useHeinzelChanges, useUndoChange } from "./changes";
import { Part } from "./JobAsk";
import { reasonOf } from "./JobAsks";
import { lines, seen } from "./words";

export function UndoChange({ sessionId, change }: { sessionId: string; change: HeinzelChange }) {
  const undo = useUndoChange(sessionId);
  const [asking, setAsking] = useState(false);
  const back = useRef<HTMLElement>(null);
  const done = useRef<HTMLParagraphElement>(null);
  const press = () =>
    undo.mutate(change, {
      // The button goes away with the change: the keyboard stays where it was.
      onSuccess: () => requestAnimationFrame(() => done.current?.focus()),
      onSettled: () => setAsking(false),
    });
  if (change.undone)
    return (
      <p ref={done} role="status" tabIndex={-1} className="text-xs text-muted-foreground outline-none">
        {t("changes.undone")}
      </p>
    );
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

/** Below an answer in the chat: what the Heinzel changed about itself in that turn, each with its Undo. */
export function TurnChanges({ sessionId, turnId }: { sessionId: string; turnId: string }) {
  const read = useHeinzelChanges(sessionId);
  const changes = read.data?.changes.filter((one) => one.turn_id === turnId) ?? [];
  // The chat has scrolled to its newest answer by now: the button takes its place at once, not below the edge later.
  if (changes.length === 0 && read.isFetching)
    return (
      <Button type="button" data-pane-action disabled className="self-start">
        <Undo2 aria-hidden />
        {t("changes.undo")}
      </Button>
    );
  if (changes.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1">
      {changes.map((change) => (
        <li key={change.change_id} className="flex min-w-0 flex-col gap-1">
          {/* The answer above says what is different; only among several does each need its own words again. */}
          {changes.length > 1 && (
            <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{seen(change.line)}</p>
          )}
          <UndoChange sessionId={sessionId} change={change} />
        </li>
      ))}
    </ul>
  );
}
