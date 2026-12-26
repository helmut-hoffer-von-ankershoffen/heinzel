// Reading back in a long conversation: "Older messages" stands above the first one, though they come by themselves to
// whoever scrolls there. That one reads at an older place is said once; the way back stands at the bottom (TimeLayer).
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import type { useConversationPages } from "./pages";

/** At an end of what is shown: brings the messages that follow there. */
export function PageButton({
  children,
  reading,
  onPress,
}: {
  children: string;
  reading: boolean;
  /** Undefined while messages are on their way. */
  onPress?: () => void;
}) {
  return (
    <div className="flex justify-center">
      <Button
        type="button"
        size="sm"
        variant="outline"
        // Not `disabled`: the button keeps the keyboard's place while it works.
        aria-disabled={onPress === undefined}
        aria-busy={reading}
        onClick={onPress}
      >
        {reading ? t("state.loading") : children}
      </Button>
    </div>
  );
}

/** Says that an older place is shown, without a line that would push the talk down; one only when messages did not come. */
export function ReadingPlace({ pages }: { pages: ReturnType<typeof useConversationPages> }) {
  const jumping = pages.busy && pages.way === "jump";
  if (pages.again)
    return (
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border px-3 py-2 text-sm">
        <p role="alert" className="min-w-0 flex-1">
          {t("durable.pageFailed")}
        </p>
        <Button type="button" size="sm" variant="outline" onClick={pages.again}>
          {t("oneChat.tryAgain")}
        </Button>
      </div>
    );
  return (
    <p role="status" className="sr-only">
      {jumping ? t("state.loading") : pages.atEnd ? "" : t("durable.olderPlace")}
    </p>
  );
}
