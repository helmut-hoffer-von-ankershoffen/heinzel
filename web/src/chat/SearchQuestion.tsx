// The search a Heinzel wants to make, or the page or pictures it wants to get, after it has seen something private, as a card in its
// chat (ADR 0213, 0241). The words or the address are its own and stand here exactly as they would go out; hz sends these
// and no others. Only a press here does.
import { useId, useRef } from "react";
import { useAnswerWebSearch, useWebSearches, useWebSearchStanding } from "@/api/queries";
import type { HeinzelLook } from "@/components/heinzel";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { CARD, CardHead } from "@/heinzel/jobs/QuestionCard";
import { lines, seen } from "@/heinzel/jobs/words";
import { SearchedFor } from "@/heinzel/SearchedFor";
import { t } from "@/i18n";
import { WEB_SEARCH } from "@/layout/connectorSearch";
import { cn } from "@/lib/utils";

/**
 * The open question of `name`, but none while it answers (`busy`); `onGoOn` has the message answered that hz wrote for
 * the press. It stays mounted then, so that a keyboard finds itself where the pressed card was.
 */
export function SearchQuestion({
  sessionId,
  name = t("chat.yourHeinzel"),
  look = {},
  newest,
  busy,
  onGoOn,
}: {
  sessionId: string;
  name?: string;
  look?: HeinzelLook;
  newest: string;
  busy: boolean;
  onGoOn: (request: { request_id: string; message: string }) => void;
}) {
  const searches = useWebSearches(sessionId, newest);
  const answer = useAnswerWebSearch(sessionId);
  const box = useRef<HTMLElement>(null);
  const title = useId();
  const goes = useId();
  // While it is read again these words stay: gone for a moment, they would move the cards under a finger.
  if (searches.isError || (searches.errorUpdateCount > 0 && !searches.data))
    return <p role="alert">{t("data.unavailable")}</p>;
  const question = busy ? null : (searches.data?.question ?? null);
  if (!question && !answer.isSuccess && !answer.isError) return null;
  const asks = question ? (`data.${question.kind}` as const) : "data.search";
  const waits = answer.isPending || searches.isFetching;
  const press = (given: "yes" | "no") => {
    if (!question || waits) return;
    answer.mutate(
      { question: question.id, answer: given },
      {
        onSuccess: (request) => {
          box.current?.focus(); // the pressed card goes away: the keyboard stays where it was
          onGoOn(request);
        },
      },
    );
  };
  return (
    <section
      ref={box}
      tabIndex={-1}
      aria-label={t(`${asks}.title`, { name })}
      className="space-y-2 text-sm outline-none"
    >
      {answer.isError && <p role="alert">{t("data.answerFailed")}</p>}
      {answer.isSuccess && (
        <p role="status" className="sr-only">
          {t("data.answered")}
        </p>
      )}
      {question && (
        <section data-asks-you="" aria-labelledby={title} aria-describedby={goes} className={cn(CARD, "border-warn")}>
          <CardHead id={title} look={look}>
            {t(`${asks}.wants`, { name })}
          </CardHead>
          <div id={goes}>
            <p>{t(`${asks}.goes`, { to: seen(question.goes_to), name })}</p>
            <blockquote className="mt-2 border-l-2 border-warn pl-3 font-medium [overflow-wrap:anywhere] whitespace-pre-line">
              {question.kind === "pictures" ? lines(question.words) : seen(question.words)}
            </blockquote>
          </div>
          <p className="text-xs text-muted-foreground">{t(`${asks}.why`)}</p>
          <div className="flex flex-wrap items-center gap-2">
            {(["yes", "no"] as const).map((given) => (
              <Button
                key={given}
                type="button"
                variant="outline" // neither answer is the one hz would like
                data-pane-action
                disabled={waits}
                onClick={() => press(given)}
              >
                {t(`${asks}.${given}`)}
              </Button>
            ))}
          </div>
        </section>
      )}
    </section>
  );
}

/** What the answer of this turn searched for and read in the web, below it. */
export function TurnSearched({ sessionId, turnId, newest }: { sessionId: string; turnId: string; newest: string }) {
  const { data } = useWebSearches(sessionId, newest);
  const turn = data?.turns.find(({ turn_id }) => turn_id === turnId);
  const failed = turn?.searched.some(({ why, instead }) => why || instead) ?? false;
  const service = useWebSearchStanding(failed).data?.service;
  const to = useSettingsTarget(WEB_SEARCH);
  const mend = failed && service ? { service, to } : undefined;
  return <SearchedFor searched={turn?.searched ?? []} read={turn?.read ?? []} mend={mend} />;
}
