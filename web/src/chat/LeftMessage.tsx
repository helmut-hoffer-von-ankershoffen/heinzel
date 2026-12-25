// Under a message that was left: the quiet "Not answered", and on a press why, and Try again (ADR 0157). Leaving it
// takes the question away, not the way back.
import { ChevronRight, RotateCcw, Settings } from "lucide-react";
import { useState } from "react";
import type { SchemaSessionSnapshot } from "@/api/client";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { aboutAccess } from "./failedTurn";
import { leftReason } from "./leftTurns";
import { useTurnState } from "./UncertainTurnRecovery";

type Message = NonNullable<SchemaSessionSnapshot["messages"]>[number];

export function LeftMessage({
  sessionId,
  message,
  own,
  settings,
  disabled,
  sent,
  onRetry,
}: Readonly<{
  sessionId: string;
  message: Message;
  /** The person's own, which stands on the right. */
  own: boolean;
  /** Where the AI's sign-in is mended, when that was the cause. */
  settings: string;
  disabled: boolean;
  /** The same words went out again since. */
  sent: boolean;
  /** Sends the same words as a new message. */
  onRetry: () => void;
}>) {
  const [open, setOpen] = useState(false);
  const service = message.origin === "daemon";
  const expired = message.status === "expired";
  // Only the person's own words can be sent anew, as under a message that still waits, and only once.
  const again = !sent && !service && !expired && !message.attachment_ids?.length;
  const reason = service ? t("oneChat.service") : expired ? t("oneChat.expired") : leftReason(sessionId, message.id);
  // Whether it had begun to act: said before the same words go out once more. Unknown, they don't go out.
  const turn = useTurnState(sessionId, message.id, open && again);
  const acted = turn.isError ? t("chat.reviewUnread") : (turn.data?.tools ?? 0) > 0 && t("oneChat.acted");
  const said = [reason, again && acted].filter(Boolean).join(" ");
  const word = t("oneChat.notAnswered");
  if (!reason && !again)
    return (
      <p data-message-state="left" className={cn("text-xs text-muted-foreground", own && "text-right")}>
        {word}
      </p>
    );
  return (
    <details
      data-message-state="left"
      className="min-w-0 text-xs text-muted-foreground"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary
        className={cn(
          "flex min-h-9 w-fit cursor-pointer list-none items-center gap-1 rounded hover:text-foreground [&::-webkit-details-marker]:hidden",
          own && "ml-auto",
        )}
      >
        <ChevronRight aria-hidden className={cn("size-3.5 shrink-0", open && "rotate-90")} />
        {word}
      </summary>
      {open && (
        <div className="space-y-1 pb-1">
          {said && <p className={cn("min-w-0 break-words", own && "text-right")}>{said}</p>}
          <span className={cn("flex w-fit flex-wrap items-center gap-2", own && "ml-auto")}>
            {again && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                data-pane-action
                disabled={disabled || turn.isLoading || turn.isError}
                onClick={onRetry}
              >
                <RotateCcw aria-hidden />
                {t("oneChat.tryAgain")}
              </Button>
            )}
            {aboutAccess(reason) && (
              <PaneAction icon={Settings} to={settings}>
                {t("durable.aiAccessLink")}
              </PaneAction>
            )}
          </span>
        </div>
      )}
    </details>
  );
}
