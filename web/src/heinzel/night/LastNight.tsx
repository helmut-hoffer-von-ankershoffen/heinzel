// What a Heinzel did last night, on its page (ADR 0223): one line, which opens to each thing it did, with Undo. There is
// nothing here until it has dreamed, and a day on which nothing happened leaves the night before.
import { ChevronRight, Undo2 } from "lucide-react";
import { useId } from "react";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { momentWords } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";
import { money } from "@/lib/cost";
import { type Night, useLastNight, useUndoNight } from "./queries";

const SUMMARY = "flex min-h-11 cursor-pointer list-none items-center gap-2 py-2 [&::-webkit-details-marker]:hidden";

/** What it read, what it left out and what it cost, in whole sentences. */
function facts({ looked_at, left_out, too_much, refused, cost_usd }: Night): string {
  return [
    t(looked_at === 1 ? "night.read.one" : "night.read.other", { count: looked_at }),
    left_out > 0 && t(left_out === 1 ? "night.leftOut.one" : "night.leftOut.other", { count: left_out }),
    too_much > 0 && t(too_much === 1 ? "night.tooMuch.one" : "night.tooMuch.other", { count: too_much }),
    refused > 0 && t(refused === 1 ? "night.refused.one" : "night.refused.other", { count: refused }),
    cost_usd !== null && t("night.cost", { usd: money(cost_usd) }),
  ]
    .filter(Boolean)
    .join(" ");
}

function Changes({ sessionId, night }: { sessionId: string; night: Night }) {
  const undo = useUndoNight(sessionId);
  if (night.changes.length === 0) return null;
  return (
    <>
      <ul className="flex flex-col gap-2">
        {night.changes.map((change) => {
          const line = seen(change.line);
          return (
            <li key={change.number} className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="min-w-0 flex-1 basis-60 [overflow-wrap:anywhere]">{line}</span>
              {change.did === "asked" ? (
                <span className="text-xs text-muted-foreground">{t("night.asked")}</span>
              ) : change.undone ? (
                <span className="text-xs text-muted-foreground">{t("changes.undone")}</span>
              ) : (
                <Button
                  type="button"
                  data-pane-action
                  disabled={undo.isPending}
                  aria-label={t("changes.undoLabel", { line })}
                  onClick={() => undo.mutate({ night: night.night, number: change.number })}
                >
                  <Undo2 aria-hidden />
                  {t("changes.undo")}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {undo.isError && <p role="alert">{reasonOf(undo.error)}</p>}
    </>
  );
}

export function LastNight({ sessionId }: { sessionId: string }) {
  const night = useLastNight(sessionId).data?.nights[0];
  const zone = useHeinzelJobs(sessionId).data?.zone;
  const title = useId();
  if (!night) return null; // it has not dreamed yet, or its nights can't be read: its page is complete without them
  return (
    <section aria-labelledby={title} className="flex flex-col gap-1">
      <h2 id={title} className="text-base font-semibold">
        {t("night.title")}
      </h2>
      <details className="group border-y border-border text-sm">
        <summary className={SUMMARY}>
          <ChevronRight aria-hidden className="size-4 shrink-0 group-open:rotate-90" />
          <span className="flex min-w-0 flex-col [overflow-wrap:anywhere]">
            <span>{seen(night.line)}</span>
            <span className="text-xs text-muted-foreground">{momentWords(night.at, zone)}</span>
          </span>
        </summary>
        <div className="flex min-w-0 flex-col gap-3 pb-4 pl-6">
          {night.day && (
            <figure className="flex flex-col gap-0.5">
              <figcaption className="text-xs font-medium text-muted-foreground">{t("night.day")}</figcaption>
              <blockquote className="border-l-2 border-border pl-3 [overflow-wrap:anywhere]">
                {seen(night.day)}
              </blockquote>
            </figure>
          )}
          <Changes sessionId={sessionId} night={night} />
          <p className="text-xs text-muted-foreground">{facts(night)}</p>
        </div>
      </details>
    </section>
  );
}
