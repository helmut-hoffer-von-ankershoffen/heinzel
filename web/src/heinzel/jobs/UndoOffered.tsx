// The one Undo hz puts under an answer after somebody else's words were in the chat (ADR 0220): what it takes back and
// how it is then stand beside it, in hz's own words, and what came of it hz keeps, like the result of a card. It takes a
// press only once it has stood there for a moment, so that a press meant for what was there before does not reach it.
// Nothing puts the keyboard on it. After the press its place stays as high as it was while its answer is the newest:
// else "answer again" slides under the finger, and a second tap asks for a new answer.
import { Undo2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useThere } from "@/api/there";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { saidOf, useCardsDone } from "./CardResults";
import { type HeinzelChanges, useUndoOffered } from "./changes";
import { seen } from "./words";

const STANDS_MS = 700;

export function UndoOffered({
  chat,
  turnId,
  offer,
  newest,
}: {
  chat: string;
  turnId: string;
  offer: HeinzelChanges["offered"][number] | undefined;
  newest: boolean;
}) {
  const undo = useUndoOffered(chat);
  const elsewhere = useThere(chat)?.workspace;
  const says = useId();
  const [stands, setStands] = useState("");
  const place = useRef<HTMLDivElement>(null);
  const said = useRef<HTMLParagraphElement>(null);
  const undone = useRef<string | null>(null);
  const done = useCardsDone(chat).findLast(({ kind, turn_id }) => kind === "undo" && turn_id === turnId);
  const [high, setHigh] = useState(0);
  const digest = offer?.digest;
  useEffect(() => {
    if (!digest) return;
    const wait = setTimeout(() => setStands(digest), STANDS_MS);
    return () => clearTimeout(wait);
  }, [digest]);
  // The button is gone with the offer: the focus goes to what stands in its place, once that is drawn.
  useEffect(() => {
    if (digest && digest !== undone.current) undone.current = null;
    if (digest || !done || !undone.current) return;
    undone.current = null;
    said.current?.focus();
  }, [digest, done]);
  if (!offer)
    return done ? (
      <div style={newest ? { minHeight: high } : undefined}>
        <p
          ref={said}
          role="status"
          tabIndex={-1}
          className="w-fit text-xs text-muted-foreground [overflow-wrap:anywhere]"
        >
          {saidOf(done)}
        </p>
      </div>
    ) : null;
  return (
    <div ref={place} className="flex min-w-0 flex-col gap-1">
      <p id={says} className="text-xs text-muted-foreground [overflow-wrap:anywhere]">
        {seen(offer.label)}. {seen(offer.will_be)}
      </p>
      {elsewhere && <p className="text-xs text-muted-foreground">{t("there.undo", { place: elsewhere })}</p>}
      {!elsewhere && (
        <div data-row-actions="" className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            data-pane-action
            disabled={undo.isPending || stands !== offer.digest}
            aria-label={t("changes.undoLabel", { line: seen(offer.label) })}
            aria-describedby={says}
            onClick={() => {
              setHigh(place.current?.offsetHeight ?? 0);
              undone.current = offer.digest;
              undo.mutate(offer);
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
      )}
    </div>
  );
}
