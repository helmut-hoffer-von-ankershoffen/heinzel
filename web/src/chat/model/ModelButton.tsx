// Beside Send: what the next answer runs on, "Sonnet 5.6 · Medium". In a narrow chat the name without its number and the
// effort as bars, so that its row keeps its room; a long name gets shorter first. A press opens the choice.
import { useLayoutEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { useWidth } from "@/lib/useWidth";
import { cn } from "@/lib/utils";
import { EFFORT_SIGN, runsOnWords, shortTitle } from "./effort";
import type { ChatModel } from "./useChatModel";

/** From this width of the chat on, all its words have room in the row under what one writes. */
const WORDS = 560;

export function ModelButton({ of, name }: Readonly<{ of: ChatModel; name: string }>) {
  const chat = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    chat.current = of.button.current?.closest<HTMLElement>("[data-chat]") ?? null;
  });
  const wide = useWidth(chat) >= WORDS;
  const next = of.view?.next ?? null;
  const words = next ? runsOnWords(next) : t("model.none");
  const Sign = next?.effort ? EFFORT_SIGN[next.effort] : null;
  return (
    <Button
      ref={of.button}
      type="button"
      variant="ghost"
      data-pane-action
      data-chat-model=""
      aria-label={t("model.button", { words, name })}
      title={t("model.button", { words, name })}
      aria-haspopup="dialog"
      aria-expanded={of.open}
      onClick={of.toggle}
      className={cn(
        "h-11 min-w-11 max-w-44 gap-1 rounded-full px-2 text-xs font-normal text-muted-foreground",
        of.open && "bg-accent text-foreground",
      )}
    >
      <span className="truncate">{wide || !next ? words : shortTitle(next.title)}</span>
      {!wide && Sign && <Sign aria-hidden className="size-4" />}
    </Button>
  );
}
