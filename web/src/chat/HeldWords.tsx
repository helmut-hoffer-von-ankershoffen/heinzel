// Under the last of the words that nobody had read when the person pressed Stop (ADR 0157): they wait until the person
// says what becomes of them. Whatever they write next takes them along. The same stands under what could not go before
// something new came; and without "Send now" under a message that goes by itself in a moment, for it can be taken back.
import { SendHorizontal, Undo2 } from "lucide-react";
import { useId } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";

export function HeldWords({
  count = 1,
  disabled = false,
  taking,
  failed,
  onSend,
  onTakeBack,
}: Readonly<{
  count?: number;
  disabled?: boolean;
  taking: boolean;
  failed: boolean;
  onSend?: () => void;
  onTakeBack: () => void;
}>) {
  const id = useId();
  const description = count > 1 ? id : undefined;
  return (
    <div className="ml-auto w-fit space-y-1 text-xs text-muted-foreground">
      {count > 1 && <p id={description}>{t("oneChat.heldTogether", { count })}</p>}
      {failed && <p role="alert">{t("oneChat.notSettled")}</p>}
      <span className="ml-auto flex w-fit flex-wrap items-center gap-2">
        {onSend && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            data-pane-action
            disabled={disabled || taking}
            aria-describedby={description}
            onClick={onSend}
          >
            <SendHorizontal aria-hidden />
            {t("oneChat.sendNow")}
          </Button>
        )}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          data-pane-action
          disabled={taking}
          aria-describedby={description}
          onClick={onTakeBack}
        >
          <Undo2 aria-hidden />
          {t("oneChat.takeBack")}
        </Button>
      </span>
    </div>
  );
}
