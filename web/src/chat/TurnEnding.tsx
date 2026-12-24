// Under an answer that ended before the work was finished: why, in a few words, and "Go on", which asks for the rest.
import type { SchemaSessionMessage } from "@/api/schema";
import { Button } from "@/components/ui/button";
import { type MessageKey, t } from "@/i18n";

type Ending = NonNullable<SchemaSessionMessage["ending"]>;

const WORDS: Record<Ending, MessageKey> = {
  requests: "chat.ending.requests",
  calls: "chat.ending.requests",
  time: "chat.ending.time",
  tokens: "chat.ending.tokens",
  loop: "chat.ending.loop",
  provider: "chat.ending.provider",
  stopped: "chat.ending.stopped",
  restart: "chat.ending.restart",
};

/** `onGoOn`: only under the newest message, and only while a message can be sent. */
export function TurnEnding({ ending, onGoOn }: { ending: Ending; onGoOn?: () => void }) {
  return (
    <div data-turn-ending={ending} className="flex flex-wrap items-center gap-2 pt-1 text-xs text-muted-foreground">
      <span>{t(WORDS[ending] ?? "chat.ending.provider")}</span>
      {onGoOn && (
        <Button type="button" size="sm" className="min-h-9" onClick={onGoOn}>
          {t("chat.goOn")}
        </Button>
      )}
    </div>
  );
}
