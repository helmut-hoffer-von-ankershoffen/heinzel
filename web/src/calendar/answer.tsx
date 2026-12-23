// My answer to a meeting, the same in every view: settled (accepted or my own) is a solid block, maybe a hatched one
// with an outline and "?", not answered an empty one with a dashed outline and a dot, declined faint and struck
// through. Never by colour alone: each state has its own shape and its word, which a screen reader says too.
import { useQueryClient } from "@tanstack/react-query";
import { Check, CircleHelp, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError, type SchemaCalendarAnswered } from "@/api/client";
import { keys } from "@/api/keys";
import { stream } from "@/api/stream";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { timeSpan } from "./eventDetailModel";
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

type Times = { start?: number; end?: number };
const epoch = (time: string) => Math.floor(Date.parse(time) / 1000);
/** The invitation's times as shown: the server answers none that moved since. A day's entry has no hours to compare. */
const timesOf = (event: CardEvent): Times =>
  event.all_day ? {} : { start: epoch(event.start), end: epoch(event.end) };

/** How long an Accept or Maybe waits for an Undo. */
export const UNDO_MS = 5_000;

type Answered = {
  event: CardEvent;
  /** The event as it is now: with the answer the calendar took, or with its new time when it moved. */
  onAnswered?: (event: CardEvent) => void;
  undo?: boolean;
  zone?: string | null;
};

/**
 * Accept, Maybe and Decline; the one given is marked as current. A click answers the calendar, which is what then shows.
 * One that moved since it was drawn is not answered: its new time is shown, and the next click is for that one.
 * With `undo` an Accept or Maybe goes out five seconds later, or at once when this view closes: a click is never lost.
 */
export function AnswerButtons({ event: drawn, onAnswered, undo = false, zone = null }: Answered) {
  const [moved, setMoved] = useState<{ id: string; was: string; start: string; end: string } | null>(null);
  const event =
    moved?.id === drawn.id && moved.was === drawn.start ? { ...drawn, start: moved.start, end: moved.end } : drawn;
  const [unchecked, setUnchecked] = useState<string | null>(null);
  const queries = useQueryClient();
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  // Declining tells the organiser: what goes out is shown first, as everywhere (ADR 0181).
  const [declining, setDeclining] = useState(false);
  const answer = async (response: (typeof ANSWERS)[number]["response"], seen = timesOf(event)) => {
    setBusy(response);
    setFailed(null);
    setUnchecked(null);
    try {
      const said = await stream<SchemaCalendarAnswered | null>("/org/calendar-answer", {}, () => {}, undefined, {
        event: event.id,
        response,
        confirmed: response === "declined",
        ...seen,
      });
      setDeclining(false);
      if (said?.moved) {
        const [start, end] = [said.moved.start, said.moved.end].map((at) => new Date(at * 1000).toISOString());
        setMoved({ id: drawn.id, was: drawn.start, start: start as string, end: end as string });
        onAnswered?.({ ...event, start: start as string, end: end as string });
        return;
      }
      setMoved(null);
      setUnchecked(said?.checked === false && seen.start !== undefined ? drawn.id : null);
      onAnswered?.({ ...event, response });
      runAttention("refresh");
    } catch (error) {
      const said = error instanceof Error ? error.message : String(error);
      // It may have gone out: the words say where to look, and the open Decline does not wait to be pressed again.
      const unsure = error instanceof ApiError && error.code === "unsure";
      if (unsure) setDeclining(false);
      setFailed(unsure ? said : t("calendar.answer.failed", { error: said }));
    } finally {
      setBusy(null);
      await queries.invalidateQueries({ queryKey: keys.org.all });
    }
  };
  // An answer is for the time that stood on the card at the click, also when the card changes before it goes out.
  const [waiting, setWaiting] = useState<{ response: "accepted" | "tentative"; seen: Times } | null>(null);
  const send = useRef(answer);
  const undone = useRef(() => {});
  send.current = answer;
  useEffect(() => {
    if (!waiting) return;
    let open = true;
    const go = () => {
      if (!open) return;
      open = false;
      setWaiting(null);
      void send.current(waiting.response, waiting.seen);
    };
    const timer = window.setTimeout(go, UNDO_MS);
    undone.current = () => {
      open = false;
      setWaiting(null);
    };
    return () => {
      window.clearTimeout(timer);
      go();
    };
  }, [waiting]);
  const click = (response: (typeof ANSWERS)[number]["response"]) => {
    if (response === "declined") return setDeclining(!declining);
    if (undo) {
      setDeclining(false);
      return setWaiting({ response, seen: timesOf(event) });
    }
    void answer(response);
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
              // Filled is what to press now, only while nothing is answered; the answer already given is outlined.
              variant={response === "accepted" && event.response === "pending" && !declining ? "solid" : "outline"}
              size="sm"
              aria-current={given || undefined}
              disabled={busy !== null || waiting !== null || given}
              className={cn(
                "disabled:opacity-100 pointer-coarse:min-h-11",
                given && "border-foreground bg-accent font-semibold ring-1 ring-foreground",
              )}
              aria-expanded={response === "declined" ? declining : undefined}
              onClick={() => click(response)}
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
      {waiting && (
        <p role="status" className="flex flex-wrap items-center gap-2 text-sm">
          {t("calendar.answer.goesOut")}
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="pointer-coarse:min-h-11"
            onClick={() => undone.current()}
          >
            {t("calendar.answer.undo")}
          </Button>
        </p>
      )}
      {!busy && !failed && moved?.id === drawn.id && (
        <p role="status" className="text-sm text-warn">
          {t("calendar.answer.moved", { when: timeSpan({ ...moved, all_day: false }, zone) })}
        </p>
      )}
      {!busy && unchecked === drawn.id && (
        <p role="status" className="text-sm">
          {t("calendar.answer.unchecked")}
        </p>
      )}
      {(busy || failed) && (
        <p role="status" className={cn("text-sm", failed ? "text-warn" : "text-muted-foreground")}>
          {failed ?? t("calendar.card.acting")}
        </p>
      )}
    </div>
  );
}
