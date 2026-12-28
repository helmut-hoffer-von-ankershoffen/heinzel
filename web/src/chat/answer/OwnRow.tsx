// Under a message of the person's: how long ago it was, and what can be done with it (ADR 0242). Its place is always
// kept free, so nothing moves when it shows. It shows on hover, on keyboard focus and after a tap; for a screen reader
// its buttons are always there.
import { Check, Copy, PencilLine, Rewind, Undo2, X } from "lucide-react";
import { useEffect, useRef } from "react";
import type { SchemaRewound } from "@/api/schema";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { agoWords, fullMoment, timeOfDay } from "@/lib/dayTime";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { useCopy } from "./copy";

/** The room under a bubble that this row stands in. */
export const ROW_ROOM = "pb-8 pointer-coarse:pb-11";

export function OwnRow({
  at,
  zone,
  shown,
  text,
  onRewind,
  onChange,
  changeBlocked = false,
}: Readonly<{
  at?: string | null;
  zone?: string;
  shown: boolean;
  /** What Copy takes; without words there is nothing to copy. */
  text: string;
  /** Absent while the message is on its way. */
  onRewind?: () => void;
  /** Puts the words into the message field; only for the newest ones. */
  onChange?: () => void;
  changeBlocked?: boolean;
}>) {
  const [copied, copy] = useCopy();
  const reach = shown ? 0 : -1; // the conversation is one tab stop, and the row belongs to the message that has it
  return (
    <div
      data-own-row={shown ? "shown" : ""}
      className={cn(
        "absolute right-0 bottom-0 flex h-8 w-max items-center text-xs text-muted-foreground transition-opacity motion-reduce:transition-none pointer-coarse:h-11",
        shown ? "opacity-100" : "pointer-events-none opacity-0",
      )}
    >
      {shown && at && (
        <span aria-hidden="true" title={fullMoment(at, zone)} data-message-time="" className="pr-1">
          {agoWords(at)}
          {/* A finger has no hover word: there the time of day stands in the row, and the day above it. */}
          <span className="hidden pointer-coarse:inline">, {timeOfDay(at, zone)}</span>
        </span>
      )}
      {onRewind && (
        <PaneAction ghost icon={Rewind} tabIndex={reach} onClick={onRewind}>
          {t("own.rewind")}
        </PaneAction>
      )}
      {text && (
        <PaneAction ghost icon={copied === "yes" ? Check : Copy} tabIndex={reach} onClick={() => copy(text)}>
          {t(copied === "yes" ? "answer.copied" : "own.copy")}
        </PaneAction>
      )}
      {onChange && (
        <span data-own-foot="">
          <PaneAction ghost icon={PencilLine} tabIndex={reach} disabled={changeBlocked} onClick={onChange}>
            {t("answer.change")}
          </PaneAction>
        </span>
      )}
      <span role="status" className="sr-only">
        {copied === "no" ? "" : t(copied === "yes" ? "answer.copied" : "answer.notCopied")}
      </span>
    </div>
  );
}

/** Before more than one exchange goes: how many messages, and what stays done whatever goes. */
export function RewindQuestion({
  goes,
  name,
  busy,
  onYes,
  onCancel,
}: Readonly<{ goes: SchemaRewound; name: string; busy: boolean; onYes: () => void; onCancel: () => void }>) {
  const box = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: true, pane: box, onClose: onCancel });
  useEffect(() => {
    // A newer browser answers with a promise, and React would take what an effect returns for its cleanup.
    box.current?.scrollIntoView?.({ block: "nearest" });
  }, []);
  return (
    <div
      ref={box}
      role="alertdialog"
      aria-label={t("rewind.ask")}
      data-rewind-question=""
      className="w-96 max-w-full space-y-1 rounded-lg border border-border p-3 text-sm"
    >
      <p className="font-medium">{t("rewind.ask")}</p>
      <p>{t("rewind.goes", { count: goes.messages, name })}</p>
      {!!goes.done?.length && (
        <div>
          <p>{t("rewind.stays", { name })}</p>
          <ul className="list-disc pl-5 [overflow-wrap:anywhere]">
            {goes.done.map((what) => (
              <li key={what}>{what}</li>
            ))}
          </ul>
        </div>
      )}
      <p className="text-muted-foreground">{t("rewind.kept")}</p>
      <PaneActions align="end" words="all">
        <PaneAction key="cancel" icon={X} onClick={onCancel}>
          {t("contrib.cancel")}
        </PaneAction>
        <PaneAction key="go" icon={Rewind} primary disabled={busy} onClick={onYes}>
          {t("rewind.do")}
        </PaneAction>
      </PaneActions>
    </div>
  );
}

/** At the end of a talk that went back, until something new is written: that it did, and the way back. */
export function RewoundLine({
  messages,
  busy,
  failed,
  onUndo,
}: Readonly<{ messages: number | null; busy: boolean; failed?: string; onUndo: () => void }>) {
  const key = messages === null ? "rewind.done.some" : messages === 1 ? "rewind.done.one" : "rewind.done.other";
  return (
    <div data-rewound="" className="flex flex-wrap items-center justify-center gap-2 text-xs text-muted-foreground">
      <p role="status">{t(key, { count: messages ?? 0 })}</p>
      <Button type="button" variant="outline" size="sm" data-pane-action disabled={busy} onClick={onUndo}>
        <Undo2 aria-hidden />
        {t("rewind.undo")}
      </Button>
      {failed && (
        <p role="alert" className="basis-full text-center">
          {failed}
        </p>
      )}
    </div>
  );
}
