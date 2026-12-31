import { Undo2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { useHeinzelChanges } from "./changes";
import { DoneElsewhere } from "./Elsewhere";
import { UndoChange } from "./UndoChange";
import { UndoOffered } from "./UndoOffered";
import { seen } from "./words";

/** Below an answer in the chat: what the Heinzel changed about itself and others in that turn, each with its Undo. */
export function TurnChanges({
  sessionId,
  turnId,
  newest = true,
}: {
  sessionId: string;
  turnId: string;
  newest?: boolean;
}) {
  const read = useHeinzelChanges(sessionId);
  const changes = read.data?.changes.filter((one) => one.turn_id === turnId) ?? [];
  // An hz from before ADR 0220 says nothing of others.
  const elsewhere = read.data?.elsewhere?.filter((one) => one.turn_id === turnId) ?? [];
  // Nor an older one of its one button after somebody else's words.
  const offer = read.data?.offered?.find((one) => one.turn_id === turnId);
  const offered = <UndoOffered chat={sessionId} turnId={turnId} offer={offer} newest={newest} />;
  // The chat has scrolled to its newest answer by now: the button takes its place at once, not below the edge later.
  if (changes.length === 0 && elsewhere.length === 0 && !offer && read.isFetching && !read.isFetchedAfterMount)
    return (
      <Button type="button" data-pane-action disabled className="self-start">
        <Undo2 aria-hidden />
        {t("changes.undo")}
      </Button>
    );
  if (changes.length === 0 && elsewhere.length === 0) return offered;
  const own = changes.length > 0 && (
    <ul className="flex flex-col gap-1">
      {changes.map((change) => (
        <li key={change.change_id} className="flex min-w-0 flex-col gap-1">
          {/* The answer above says what is different; only among several does each need its own words again. */}
          {changes.length > 1 && (
            <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{seen(change.line)}</p>
          )}
          <UndoChange
            sessionId={sessionId}
            change={change}
            restored={
              change.undone && change.entry_id
                ? read.data?.changes.find(
                    (one) => !one.undone && one.entry_id === change.entry_id && one.undoes.includes(change.change_id),
                  )?.line
                : undefined
            }
          />
        </li>
      ))}
    </ul>
  );
  return (
    <>
      {own}
      {elsewhere.length > 0 && <DoneElsewhere chat={sessionId} all={elsewhere} />}
      {offered}
    </>
  );
}
