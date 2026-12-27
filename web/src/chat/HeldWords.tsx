// Under the last of the words that nobody had read when the person pressed Stop (ADR 0157): they wait until the person
// says what becomes of them. Whatever they write next takes them along.
import { SendHorizontal, Undo2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";

export function HeldWords({
  disabled,
  failed,
  onSend,
  onTakeBack,
}: Readonly<{ disabled: boolean; failed: boolean; onSend: () => void; onTakeBack: () => void }>) {
  return (
    <div className="ml-auto w-fit space-y-1 text-xs text-muted-foreground">
      {failed && <p role="alert">{t("oneChat.notSettled")}</p>}
      <span className="ml-auto flex w-fit flex-wrap items-center gap-2">
        <Button type="button" variant="outline" size="sm" data-pane-action disabled={disabled} onClick={onSend}>
          <SendHorizontal aria-hidden />
          {t("oneChat.sendNow")}
        </Button>
        <Button type="button" variant="ghost" size="sm" data-pane-action disabled={disabled} onClick={onTakeBack}>
          <Undo2 aria-hidden />
          {t("oneChat.takeBack")}
        </Button>
      </span>
    </div>
  );
}
