// Reading back in a long conversation: "Older messages" stands above the first one, and whoever came to an older place
// from the search sees that it is one, with the way back to the end always in reach.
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

/** One line above the conversation while it isn't at its end, or when messages did not come. */
export function ReadingPlace({
  pages,
  onNewest,
}: {
  pages: ReturnType<typeof useConversationPages>;
  onNewest: () => void;
}) {
  const jumping = pages.busy && pages.way === "jump";
  if (pages.atEnd && !pages.again && !jumping) return null;
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border px-3 py-2 text-sm">
      {pages.again ? (
        <p role="alert" className="min-w-0 flex-1">
          {t("durable.pageFailed")}
        </p>
      ) : (
        <p role="status" className="min-w-0 flex-1 text-muted-foreground">
          {jumping ? t("state.loading") : t("durable.olderPlace")}
        </p>
      )}
      {pages.again && (
        <Button type="button" size="sm" variant="outline" onClick={pages.again}>
          {t("oneChat.tryAgain")}
        </Button>
      )}
      {!pages.atEnd && (
        <Button type="button" size="sm" variant="outline" onClick={onNewest}>
          {t("durable.newest")}
        </Button>
      )}
    </div>
  );
}
