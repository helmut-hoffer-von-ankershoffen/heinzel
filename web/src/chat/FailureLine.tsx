// One line under a message that got no answer: what happened, "Try again" and "Leave it" (ADR 0157). It stands at the
// person's own words, so it is no alarm: nothing they wrote was wrong. Only a failure that happens in front of the person is an alert; one found on
// reopening is shown, not shouted.
import { RotateCcw, Settings } from "lucide-react";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

export function FailureLine({
  sent,
  reason,
  acted = false,
  blocked = false,
  announce = false,
  disabled = false,
  settings,
  own = true,
  onRetry,
  onLeave,
}: {
  /** hz has the message, so it is the answer that is missing. */
  sent: boolean;
  /** Why, in one sentence; without one the line says only that there is no answer. */
  reason?: string;
  /** The turn had asked for tools: another try may do the same once more. */
  acted?: boolean;
  /** No message can be answered now, which is said once above the field: neither the reason nor another try here. */
  blocked?: boolean;
  announce?: boolean;
  disabled?: boolean;
  /** Where the AI's sign-in is mended, when that is the cause. */
  settings?: string;
  /** Under the person's own bubble, which stands on the right. */
  own?: boolean;
  /** Missing where trying again is not possible: the words are gone, or another service asked. */
  onRetry?: () => void;
  onLeave: () => void;
}) {
  const word = t(sent ? "oneChat.notAnswered" : "oneChat.notSent");
  const why = blocked ? undefined : reason;
  return (
    <div
      role={announce ? "alert" : undefined}
      data-message-state={sent ? "not-answered" : "not-sent"}
      className="space-y-1 text-xs text-muted-foreground"
    >
      <p className={cn("min-w-0 break-words", own && "text-right")}>
        <span className="font-medium text-foreground">{why ? `${word}:` : `${word}.`}</span>
        {why && ` ${why}`}
        {acted && ` ${t("oneChat.acted")}`}
      </p>
      <span className={cn("flex w-fit flex-wrap items-center gap-2", own && "ml-auto")}>
        {onRetry && !blocked && (
          <Button type="button" variant="outline" size="sm" data-pane-action disabled={disabled} onClick={onRetry}>
            <RotateCcw aria-hidden />
            {t("oneChat.tryAgain")}
          </Button>
        )}
        <Button type="button" variant="ghost" size="sm" data-pane-action disabled={disabled} onClick={onLeave}>
          {t("oneChat.leave")}
        </Button>
        {settings && !blocked && (
          <PaneAction icon={Settings} to={settings}>
            {t("durable.aiAccessLink")}
          </PaneAction>
        )}
      </span>
    </div>
  );
}
