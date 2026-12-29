// While an answer is worked on, one line under what it has done so far (`steps/`) says for how long, what goes on now and
// how much runs beside it. It opens to what runs, each with Stop.

import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api, problem } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaAnswerDid, SchemaStepNow, SchemaTurnStep, SchemaUserTurnState } from "@/api/schema";
import type { StreamEvent } from "@/api/stream";
import { showInChat } from "@/chat/showInChat";
import { useKeepsFocus } from "@/chat/steps/opened";
import { type SoFar, useLanguage, useSoFar } from "@/chat/steps/read";
import type { Say } from "@/chat/steps/talk";
import { besideWords, nowWords } from "@/chat/steps/words";
import { HeinzelAtWork, PICTURES, type Picture } from "@/components/HeinzelAtWork";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { AtWork } from "@/crew/AtWork";
import { useAtWork } from "@/crew/works";
import { type MessageKey, t, tIn } from "@/i18n";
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
  /** hz's own word for what goes on, a picture's name; none from an hz that doesn't say it. */
  kind?: string;
  /** The same of the last tool, which stays while the model thinks on. */
  tool?: string;
  /** What it has said and done, and when that was read; missing where this window has its stream (`steps/read.ts`). */
  did?: SchemaAnswerDid | null;
  asked?: number;
};

const withKind = (work: Work, kind: string): Work => ({ ...work, kind, tool: kind === "think" ? work.tool : kind });

/** What the stream says next; null for an event that says nothing about the work. */
export function workAfter(work: Work, event: StreamEvent): Work | null {
  if (event.event === "text") return work.writing ? null : { ...work, writing: true };
  const { turn, step, title, kind, request_id, seconds } = event.data;
  if (event.event === "doing") return typeof kind === "string" ? withKind(work, kind) : null;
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
  kind: state.doing_kind,
  tool: state.doing_kind === "think" ? undefined : state.doing_kind,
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

/** The step that goes on; null while the model thinks, and never one that has ended. */
function stepNow(work: Work, { did, asked }: SoFar): SchemaStepNow | null {
  if (!did?.now) return null;
  // The stream says at once that a step is over, and what was read of it may be older. But of several at the same time
  // the others go on, as the group above the line says too.
  const several = (did.pieces ?? []).reduce((all, { running }) => all + (running ?? 0), 0) > 1;
  return work.title || several || (work.over !== undefined && asked > work.over) ? did.now : null;
}

/** It is on its way to hz. */
const isGoing = (work: Work) => work.turn === null && work.title !== "";

/** What goes on, in hz's own words. */
function doingNow(say: Say, work: Work, step: SchemaStepNow | null, named: string): string {
  if (isGoing(work)) return work.title;
  if (work.writing) return say("steps.writes");
  return step ? nowWords(say, step, named) : say("steps.thinks");
}

const SHOWS: Record<Exclude<SchemaStepNow["kind"], "tool">, Picture> = {
  command: "work",
  search: "search",
  page: "read",
  "file-read": "read",
  "file-written": "write",
  helper: "helpers",
  question: "wait",
};

/** The picture of what the words say. Of a tool hz tells which; one this page doesn't know, or none: it works. */
function pictureOf(work: Work, step: SchemaStepNow | null, stopping: boolean): Picture {
  if (stopping || work.behind) return "wait";
  if (isGoing(work)) return "goes";
  if (work.writing) return "write";
  if (!step) return "think";
  return step.kind === "tool" ? (PICTURES.find((each) => each === work.tool) ?? "work") : SHOWS[step.kind];
}

const NO_LOOK: HeinzelLook = {};
/** The room of the picture before the words. */
const BESIDE = "pl-[3.375rem]";

export function WorkingLine({
  sessionId,
  name,
  look = NO_LOOK,
  work,
  newest = "",
  stopping,
  finishing = "",
}: {
  sessionId: string;
  name: string;
  look?: HeinzelLook;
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
  const step = stepNow(work, soFar);
  const language = useLanguage(sessionId, soFar.did);
  const say: Say = (key, values) => tIn(language, key, values);
  const doing = stopping
    ? finishing
      ? t("chat.stopping.first", { title: finishing })
      : t("chat.stopping")
    : work.behind
      ? t("chat.work.behind", { name })
      : doingNow(say, work, step, waited?.title ?? "");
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
  const row = cn("flex min-h-11 w-full min-w-0 items-center gap-1 rounded text-left pointer-fine:min-h-9", BESIDE);
  return (
    <div ref={whole} data-working-line="" className="relative min-w-0 text-sm text-muted-foreground">
      {/* Placed by a box of its own: the figure's own styles place what it holds. */}
      <span className="pointer-events-none absolute top-0 left-0 flex h-11 items-center pointer-fine:h-9">
        <HeinzelAtWork key={work.requestId} look={look} does={pictureOf(work, step, stopping)} since={work.began} />
      </span>
      {/* Said once to a screen reader; the line itself changes every second and is read when it is looked for. */}
      <span role="status" className="sr-only">
        {t("chat.work.for", { name })}
      </span>
      {running.length > 0 || open ? (
        <Button
          ref={place}
          type="button"
          variant="ghost"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className={cn(
            row,
            "h-auto justify-start px-0 font-normal hover:bg-transparent hover:text-foreground [&_svg]:size-3.5",
          )}
        >
          {line}
          <ChevronRight aria-hidden className={cn("size-3.5 shrink-0 text-icon", open && "rotate-90")} />
        </Button>
      ) : (
        <div ref={place} tabIndex={-1} className={cn(row, "outline-none")}>
          {line}
        </div>
      )}
      {open && <AtWork sessionId={sessionId} name={name} newest={newest} answering field={at} listed />}
    </div>
  );
}

/** Closed until it is asked for; what it holds is read only then. */
export function Fold({
  summary,
  className,
  children,
}: {
  summary: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <details className="min-w-0" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary
        className={cn(
          "flex min-h-9 cursor-pointer list-none items-center gap-1.5 rounded hover:text-foreground [&::-webkit-details-marker]:hidden",
          className,
        )}
      >
        <ChevronRight aria-hidden="true" className={cn("size-3.5 shrink-0", open && "rotate-90")} />
        {summary}
      </summary>
      {open && <div className="space-y-2 pb-1">{children}</div>}
    </details>
  );
}

const ENDED: Partial<Record<SchemaTurnStep["status"], MessageKey>> = {
  running: "chat.steps.running",
  proposed: "chat.steps.proposed",
  failed: "chat.steps.failed",
  denied: "chat.steps.denied",
  unchanged: "chat.steps.unchanged",
  impossible: "chat.steps.impossible",
  dropped: "chat.steps.dropped",
};

export function StepList({
  sessionId,
  turnId,
  step,
  children,
}: {
  sessionId: string;
  turnId: string;
  step?: number;
  /** Comes with the steps, never before them: they would push it away from under a finger. */
  children?: ReactNode;
}) {
  const steps = useQuery({
    queryKey: keys.heinzel.chatTurnSteps(sessionId, turnId, step),
    queryFn: async () => {
      const { data, error, response } = await api.GET("/heinzel/chat-turn-steps", {
        params: { query: { session_id: sessionId, turn_id: turnId } },
      });
      if (!response.ok || !data) throw problem(response.status, error);
      if (data.turn_id !== turnId) throw new Error("Unexpected turn");
      return data;
    },
    placeholderData: (previous) => previous, // the list stays while the next step is read
    retry: false,
  });
  const list = useRef<HTMLElement>(null);
  const read = steps.data !== undefined;
  useEffect(() => {
    if (read) showInChat(list.current); // opened at the end of the chat, it is seen whole
  }, [read]);
  if (steps.isError)
    return (
      <>
        <p role="alert" className="text-xs">
          {t("chat.steps.unread")}
        </p>
        {children}
      </>
    );
  return (
    <>
      <section
        ref={list}
        aria-label={t("chat.steps.list")}
        // biome-ignore lint/a11y/noNoninteractiveTabindex: a long list scrolls in here, by the keyboard as well
        tabIndex={0}
        className="max-h-60 overflow-y-auto rounded border border-border px-2 py-1 text-xs"
      >
        <ol>
          {(steps.data?.items ?? []).map((item) => {
            const ended = ENDED[item.status];
            return (
              <li key={item.step} data-step={item.status} className="flex min-w-0 gap-2 py-0.5">
                <span className="w-5 shrink-0 text-right tabular-nums">{item.step}</span>
                <span className="min-w-0 flex-1 break-words text-foreground">{item.title}</span>
                <span className="shrink-0 tabular-nums">{ended ? t(ended) : clock(Math.round(item.seconds ?? 0))}</span>
              </li>
            );
          })}
        </ol>
      </section>
      {read && children}
    </>
  );
}
