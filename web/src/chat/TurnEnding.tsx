// Under an answer that ended before the work was finished: why, in a few words, and "Go on", which asks for the rest.
// Whoever does not see the page hears what became of their Stop, in one live region that is always there.
import { Settings } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { SchemaSessionMessage } from "@/api/schema";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { limitSetting } from "@/heinzel/wrongAi";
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

/** A stopped answer without a word or a step of its own: hz's sentence in it says what the line under it says. */
export const nothingBeforeStop = ({ ending, steps, text }: Pick<SchemaSessionMessage, "ending" | "steps" | "text">) =>
  ending === "stopped" && !steps && text === "You stopped this answer. Nothing was done yet.";

/**
 * `limit`: the setting whose limit in dollars ended it. `onGoOn`: only under the newest message, and only while a
 * message can be sent.
 */
export function TurnEnding({ ending, limit, onGoOn }: { ending: Ending; limit?: string | null; onGoOn?: () => void }) {
  return (
    <div data-turn-ending={ending} className="flex flex-wrap items-center gap-2 pt-1 text-xs text-muted-foreground">
      <span>{t(limit ? "chat.ending.limit" : (WORDS[ending] ?? "chat.ending.provider"))}</span>
      {onGoOn && (
        <Button type="button" size="sm" data-pane-action className="min-h-9" onClick={onGoOn}>
          {t("chat.goOn")}
        </Button>
      )}
      {limit && (
        <PaneActions className="mt-0 border-t-0 p-0">
          <PaneAction icon={Settings} to={limitSetting(limit)}>
            {t("chat.limit.change")}
          </PaneAction>
        </PaneActions>
      )}
    </div>
  );
}

/**
 * Says "Stopping…", then why the answer ended, once, and only for a Stop in this window. `last`: the newest message.
 * The region is there before it says anything: one that appears together with its words is often not read out.
 */
export function StopSaid({ stopping, last }: { stopping: boolean; last?: SchemaSessionMessage }) {
  const [said, setSaid] = useState("");
  /** The newest message when Stop was pressed; the answer it is about is a later one. */
  const before = useRef<string | null>(null);
  const { id = "", role, ending } = last ?? {};
  useEffect(() => {
    if (stopping) {
      before.current ??= id;
      return setSaid(t("chat.stopping"));
    }
    const answered = before.current !== null && role === "assistant" && id !== before.current;
    setSaid(answered && ending ? t(WORDS[ending] ?? "chat.ending.provider") : "");
    if (answered) before.current = null;
  }, [stopping, id, role, ending]);
  return (
    <p data-stop-said="" role="status" className="sr-only">
      {said}
    </p>
  );
}
