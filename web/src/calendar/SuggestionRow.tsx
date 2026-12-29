// A Heinzel's suggestion among the entries of its day: dotted, because it is not in the calendar (ADR 0248).
import { useId } from "react";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";
import { from, type Suggestion, until, useAnswerSuggestion } from "./suggestions";

export function SuggestionRow({ one, tz, act }: { one: Suggestion; tz: string | null; act: boolean }) {
  const answer = useAnswerSuggestion();
  const mails = useId();
  const busy = answer.isPending || !act;
  const mail = one.guests_told > 0 && !one.unsure;
  return (
    <li
      data-suggestion={one.hand_id}
      className="ml-0.5 flex min-w-0 gap-3 rounded-md border-2 border-dotted border-muted-foreground/60 p-2"
    >
      <span className="w-12 shrink-0 text-sm text-muted-foreground tabular-nums">
        {one.all_day ? (
          t("calendar.allDay")
        ) : (
          <>
            <span className="block">{from(one, tz)}</span>
            <span className="block">{until(one, tz)}</span>
          </>
        )}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        {!one.unsure && (
          <p className="text-xs text-muted-foreground">
            {t(one.moves ? "calendar.suggestion.move" : "calendar.suggestion.new", { name: one.by })}
          </p>
        )}
        <p className="font-medium [overflow-wrap:anywhere]">{one.title || t("calendar.noTitle")}</p>
        {one.place && <p className="text-sm text-muted-foreground [overflow-wrap:anywhere]">{one.place}</p>}
        {one.notes && <p className="text-sm whitespace-pre-line [overflow-wrap:anywhere]">{one.notes}</p>}
        {one.why && <p className="text-sm [overflow-wrap:anywhere]">{one.why}</p>}
        {one.unsure && (
          <p role="status" className="text-sm">
            {t("calendar.suggestion.unsure")}
          </p>
        )}
        {mail && (
          <p id={mails} className="text-sm">
            {t("calendar.suggestion.mails", { count: one.guests_told })}
          </p>
        )}
        <div data-row-actions="" className="flex flex-wrap items-center gap-2 pt-1">
          {!one.unsure && (
            <Button
              type="button"
              data-pane-action
              disabled={busy}
              aria-label={t("calendar.suggestion.takeLabel", { title: one.title })}
              aria-describedby={mail ? mails : undefined}
              onClick={() => answer.mutate({ one, take: true })}
            >
              {t(answer.isPending && answer.variables.take ? "calendar.suggestion.taking" : "calendar.suggestion.take")}
            </Button>
          )}
          <Button
            type="button"
            variant="ghost"
            data-pane-action
            disabled={busy}
            aria-label={t(one.unsure ? "calendar.suggestion.removeLabel" : "calendar.suggestion.noLabel", {
              title: one.title,
            })}
            onClick={() => answer.mutate({ one, take: false })}
          >
            {t(one.unsure ? "calendar.suggestion.remove" : "calendar.suggestion.no")}
          </Button>
        </div>
        {answer.isError && !one.unsure && (
          <p role="alert" className="text-sm">
            {t("calendar.suggestion.failed", { reason: reasonOf(answer.error) })}
          </p>
        )}
      </div>
    </li>
  );
}
