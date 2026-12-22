// My answer to a meeting, the same in every view: settled (accepted or my own) is a solid block, maybe a hatched one
// with an outline and "?", not answered an empty one with a dashed outline and a dot, declined faint and struck
// through. Never by colour alone: each state has its own shape and its word, which a screen reader says too.
import { useQueryClient } from "@tanstack/react-query";
import { Check, CircleHelp, X } from "lucide-react";
import { useState } from "react";
import { keys } from "@/api/keys";
import { stream } from "@/api/stream";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import type { CardEvent } from "./meetings";
import { runAttention } from "./meetings";

export type Look = "settled" | "maybe" | "asked" | "declined";

export function lookOf(event: Pick<CardEvent, "response">): Look {
  switch (event.response) {
    case "tentative":
      return "maybe";
    case "pending":
      return "asked";
    case "declined":
      return "declined";
    default:
      return "settled";
  }
}

/** A plan of mine: what counts as next, as running and as taken time. */
export const settled = (event: Pick<CardEvent, "response">) => lookOf(event) === "settled";

/** The block of each state; its text stays the page's own ink, on every theme. */
export const LOOK: Record<Look, string> = {
  settled: "border border-transparent bg-muted",
  // Text over the hatching is always the full ink.
  maybe:
    "border border-muted-foreground [&_.text-muted-foreground]:text-foreground bg-[repeating-linear-gradient(135deg,var(--color-muted)_0_5px,transparent_5px_10px)]",
  asked: "border border-dashed border-muted-foreground",
  declined: "border border-transparent text-muted-foreground",
};

const WORD = {
  maybe: "calendar.answer.maybe",
  asked: "calendar.answer.asked",
  declined: "calendar.answer.declined",
} as const;

/** The state's mark and word; nothing for a settled meeting, which is the normal case. */
export function AnswerMark({ look, className }: { look: Look; className?: string }) {
  if (look === "settled") return null;
  return (
    <span
      data-answer={look}
      className={cn("inline-flex items-center gap-1 text-[11px] leading-4 font-medium whitespace-nowrap", className)}
    >
      {look === "maybe" && (
        <span
          aria-hidden="true"
          className="inline-flex size-3.5 items-center justify-center rounded-full border border-current bg-background text-[10px] leading-none"
        >
          ?
        </span>
      )}
      {look === "asked" && <span aria-hidden="true" className="size-2 rounded-full bg-primary" />}
      {t(WORD[look])}
    </span>
  );
}

const ANSWERS = [
  { response: "accepted", icon: Check },
  { response: "tentative", icon: CircleHelp },
  { response: "declined", icon: X },
] as const;

/** Accept, Maybe and Decline; the one given is marked as current. A click answers the calendar, which is what then shows. */
export function AnswerButtons({ event, onAnswered }: { event: CardEvent; onAnswered?: (event: CardEvent) => void }) {
  const queries = useQueryClient();
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  // Declining tells the organiser: what goes out is shown first, as everywhere (ADR 0181).
  const [declining, setDeclining] = useState(false);
  const answer = async (response: (typeof ANSWERS)[number]["response"]) => {
    setBusy(response);
    setFailed(null);
    try {
      await stream("/org/calendar-answer", {}, () => {}, undefined, {
        event: event.id,
        response,
        confirmed: response === "declined",
      });
      onAnswered?.({ ...event, response });
      runAttention("refresh");
    } catch (error) {
      setFailed(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(null);
      setDeclining(false);
      await queries.invalidateQueries({ queryKey: keys.org.all });
    }
  };
  return (
    <div className="space-y-1.5">
      <fieldset className="flex flex-wrap gap-2 max-sm:gap-1.5">
        <legend className="sr-only">{t("calendar.answer.legend")}</legend>
        {ANSWERS.map(({ response, icon: Icon }) => {
          const given = event.response === response;
          return (
            <Button
              key={response}
              type="button"
              variant={
                given || (response === "accepted" && event.response === "pending" && !declining) ? "solid" : "outline"
              }
              size="sm"
              aria-current={given || undefined}
              disabled={busy !== null || given}
              className="disabled:opacity-100 pointer-coarse:min-h-11"
              aria-expanded={response === "declined" ? declining : undefined}
              onClick={() => (response === "declined" ? setDeclining(!declining) : void answer(response))}
            >
              <Icon aria-hidden="true" />
              {t(`calendar.answer.give.${response}`)}
            </Button>
          );
        })}
      </fieldset>
      {declining && (
        <fieldset
          aria-label={t("calendar.card.draftDecline", { title: event.title || t("calendar.noTitle") })}
          className="space-y-2 rounded-lg border border-border bg-card p-2.5"
        >
          <p className="text-sm">{t("calendar.answer.declineSays")}</p>
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="solid"
              size="sm"
              disabled={busy !== null}
              className="pointer-coarse:min-h-11"
              onClick={() => void answer("declined")}
            >
              {t("calendar.card.draftDeclineSend")}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={busy !== null}
              className="pointer-coarse:min-h-11"
              onClick={() => setDeclining(false)}
            >
              {t("calendar.card.notNow")}
            </Button>
          </div>
        </fieldset>
      )}
      {(busy || failed) && (
        <p role="status" className={cn("text-sm", failed ? "text-warn" : "text-muted-foreground")}>
          {failed ? t("calendar.answer.failed", { error: failed }) : t("calendar.card.acting")}
        </p>
      )}
    </div>
  );
}
