// While an answer is worked on, one line under what it has done so far (`steps/`) says for how long, what goes on now and
// how much runs beside it. It opens to what runs, each with Stop.
import { ChevronRight } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import type { SchemaAnswerDid, SchemaUserTurnState } from "@/api/schema";
import type { StreamEvent } from "@/api/stream";
import { showInChat } from "@/chat/showInChat";
import { useKeepsFocus } from "@/chat/steps/opened";
import { type SoFar, useLanguage, useSoFar } from "@/chat/steps/read";
import type { Say } from "@/chat/steps/talk";
import { besideWords, nowWords } from "@/chat/steps/words";
import { AtWork } from "@/crew/AtWork";
import { useAtWork } from "@/crew/works";
import { t, tIn } from "@/i18n";
import { cn } from "@/lib/utils";

/** What is known of a running answer: from its stream in the window that waits for it, else from the turn's state. */
export type Work = {
  requestId: string;
  /** The turn its steps are read by, and its answer known by; null until its stream, or its state, told it. */
  turn: string | null;
  step: number;
  title: string;
  /** When it began, by this window's clock. */
  began: number;
  /** The words of the answer are being written. */
  writing?: boolean;
  /** When the stream said that a step is over; what was read of the answer before that may still name it. */
  over?: number;
  /** A run of the Heinzel's own that ends before the answer begins, as a Stop names it; `began` is then the run's. */
  behind?: string;
  /** What it has said and done, and when that was read; missing where this window has its stream (`steps/read.ts`). */
  did?: SchemaAnswerDid | null;
  asked?: number;
};

/** What the stream says next; null for an event that says nothing about the work. */
export function workAfter(work: Work, event: StreamEvent): Work | null {
  if (event.event === "text") return work.writing ? null : { ...work, writing: true };
  const { turn, step, title, request_id, seconds } = event.data;
  if (event.event === "waits") {
    if (typeof request_id !== "string") {
      const { behind: _, ...own } = work; // nothing comes first any more
      return { ...own, began: Date.now() };
    }
    return { ...work, behind: request_id, began: Date.now() - (typeof seconds === "number" ? seconds : 0) * 1000 };
  }
  if (event.event === "turn") {
    if (typeof turn !== "string") return null;
    return { ...work, turn };
  }
  if (event.event !== "step" || typeof step !== "number" || typeof title !== "string") return null;
  const its = typeof turn === "string" ? turn : work.turn;
  return { ...work, turn: its, step, title, writing: false, ...(title ? {} : { over: Date.now() }) };
}

/** The work as the turn's state tells it, read at `readAt`. */
export const workOf = (state: SchemaUserTurnState, readAt: number): Work => ({
  requestId: state.request_id,
  turn: state.turn_id ?? null,
  step: state.step ?? 0,
  title: state.doing ?? "",
  began: readAt - (state.seconds ?? 0) * 1000,
  did: state.did ?? null,
  asked: readAt,
  ...(state.waits_for ? { behind: state.waits_for } : {}),
});

/** `1:40`, `12:05` or `1:02:03`. */
export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const pad = (value: number) => String(value).padStart(2, "0");
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor(whole / 60) % 60;
  return `${hours ? `${hours}:${pad(minutes)}` : minutes}:${pad(whole % 60)}`;
}

/** The clock of one answer. hz tells whole seconds, so the earliest beginning heard of counts: time never runs back. */
function useClock({ requestId: id, behind = "", began }: Work): string {
  const requestId = `${id} ${behind}`;
  const first = useRef({ requestId, began });
  if (first.current.requestId !== requestId) first.current = { requestId, began };
  first.current.began = Math.min(first.current.began, began);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return clock((now - first.current.began) / 1000);
}

/** What goes on, in hz's own words for the step it is at and never those of one that has ended. */
function doingNow(say: Say, work: Work, { did, asked }: SoFar, named: string): string {
  if (work.turn === null && work.title) return work.title; // it is on its way to hz
  if (work.writing) return say("steps.writes");
  if (!did?.now) return say("steps.thinks");
  // The stream says at once that a step is over, and what was read of it may be older. But of several at the same time
  // the others go on, as the group above the line says too.
  const several = (did.pieces ?? []).reduce((all, { running }) => all + (running ?? 0), 0) > 1;
  const goesOn = work.title || several || (work.over !== undefined && asked > work.over);
  return goesOn ? nowWords(say, did.now, named) : say("steps.thinks");
}

export function WorkingLine({
  sessionId,
  name,
  work,
  newest = "",
  stopping,
  finishing = "",
}: {
  sessionId: string;
  name: string;
  work: Work;
  /** The newest message, as the line above the message box has it. */
  newest?: string;
  stopping: boolean;
  /** What has begun to change something, and ends before the answer stops. */
  finishing?: string;
}) {
  const time = useClock(work);
  const { running } = useAtWork(sessionId, newest, true);
  const [open, setOpen] = useState(false);
  const waited = running.find((each) => each.waited && each.kind === "command");
  const beside = running.filter((each) => !each.waited).length;
  const soFar = useSoFar(sessionId, work);
  const language = useLanguage(sessionId, soFar.did);
  const say: Say = (key, values) => tIn(language, key, values);
  const doing = stopping
    ? finishing
      ? t("chat.stopping.first", { title: finishing })
      : t("chat.stopping")
    : work.behind
      ? t("chat.work.behind", { name })
      : doingNow(say, work, soFar, waited?.title ?? "");
  const keeps = useKeepsFocus(`${sessionId}.now`);
  const at = useRef<HTMLElement>(null);
  const place = useCallback(
    (element: HTMLElement | null) => {
      at.current = element;
      return keeps(element);
    },
    [keeps],
  );
  const whole = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (open) showInChat(whole.current); // it is the last line: what it opens to would lie below the edge
  }, [open]);
  const line = (
    // The words give way at a narrow width, unless they say what one waits for; the time and the count always stay.
    <span className="flex min-w-0 flex-1 items-baseline">
      <span
        aria-hidden
        className="mr-2 size-1.5 shrink-0 self-center rounded-full bg-primary motion-safe:animate-pulse"
      />
      <span data-elapsed="" className="shrink-0 whitespace-pre tabular-nums">
        {time} ·{" "}
      </span>
      <span data-doing="" className={cn("min-w-0", !work.behind && "truncate")}>
        {doing}
      </span>
      {beside > 0 && (
        <span data-beside="" className="shrink-0 whitespace-pre">
          {" "}
          · {besideWords(say, beside)}
        </span>
      )}
    </span>
  );
  const row = "flex min-h-11 w-full min-w-0 items-center gap-1 rounded text-left pointer-fine:min-h-9";
  return (
    <div ref={whole} data-working-line="" className="min-w-0 text-sm text-muted-foreground">
      {/* Said once to a screen reader; the line itself changes every second and is read when it is looked for. */}
      <span role="status" className="sr-only">
        {t("chat.work.for", { name })}
      </span>
      {running.length > 0 || open ? (
        <button
          ref={place}
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className={cn(row, "hover:text-foreground")}
        >
          {line}
          <ChevronRight aria-hidden className={cn("size-3.5 shrink-0 text-icon", open && "rotate-90")} />
        </button>
      ) : (
        <div ref={place} tabIndex={-1} className={cn(row, "outline-none")}>
          {line}
        </div>
      )}
      {open && <AtWork sessionId={sessionId} name={name} newest={newest} answering field={at} listed />}
    </div>
  );
}

/** Under an answer: how many steps it took and for how long. The steps themselves stand above its words. */
export function StepsTaken({
  steps,
  seconds,
  children,
}: {
  steps: number;
  seconds?: number | null;
  /** The exact record, under the plain words. */
  children?: ReactNode;
}) {
  const count = steps === 1 ? t("chat.steps.one") : t("chat.steps.many", { count: String(steps) });
  return (
    <div data-steps-taken="" className="min-w-0 text-xs text-muted-foreground">
      <Fold summary={<span>{t("answer.more")}</span>}>
        <p>{typeof seconds === "number" ? `${count} · ${clock(seconds)}` : count}</p>
        {children}
      </Fold>
    </div>
  );
}

/** Closed until it is asked for; what it holds is read only then. */
export function Fold({ summary, children }: { summary: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="min-w-0" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="flex min-h-9 cursor-pointer list-none items-center gap-1.5 rounded hover:text-foreground [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden="true" className={cn("size-3.5 shrink-0", open && "rotate-90")} />
        {summary}
      </summary>
      {open && <div className="space-y-2 pb-1">{children}</div>}
    </details>
  );
}
