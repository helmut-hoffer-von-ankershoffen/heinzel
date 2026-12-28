// While an answer is worked on, one line says what hz does now, which step that is and for how long; the steps behind
// it fold under the line, and later under the answer. The words are each operation's own title, never the model's.
import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { api, problem } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaTurnStep, SchemaUserTurnState } from "@/api/schema";
import type { StreamEvent } from "@/api/stream";
import { showInChat } from "@/chat/showInChat";
import { HeinzelAtWork, PICTURES, type Picture } from "@/components/HeinzelAtWork";
import type { HeinzelLook } from "@/components/heinzel";
import { type MessageKey, t } from "@/i18n";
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
  /** A run of the Heinzel's own that ends before the answer begins, as a Stop names it; `began` is then the run's. */
  behind?: string;
  /** hz's own word for what goes on, a picture's name; none from an hz that doesn't say it. */
  kind?: string;
  /** The same of the last tool, which stays while the model thinks on. */
  tool?: string;
};

/** How long the words and the picture of a step stay at least, once its tool has come back and the model thinks on. */
const STAYS_MS = 700;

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
  return { ...work, turn: typeof turn === "string" ? turn : work.turn, step, title, writing: false };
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

/** Whether the model thinks between two steps; a step that is over at once is still seen for a moment. */
function useThinks({ kind, step }: Work): boolean {
  const between = kind === "think" && step > 0;
  const began = useRef({ step, at: Date.now() });
  if (began.current.step !== step) began.current = { step, at: Date.now() };
  const [thinks, setThinks] = useState(between);
  useEffect(() => {
    if (!between) return setThinks(false);
    const timer = window.setTimeout(() => setThinks(true), Math.max(0, began.current.at + STAYS_MS - Date.now()));
    return () => window.clearTimeout(timer);
  }, [between]);
  return between && thinks;
}

/** The picture of what happens now. One of a newer hz that this page doesn't know, or none: it works. */
function pictureOf(work: Work, thinks: boolean, stopping: boolean): Picture {
  if (stopping || work.behind) return "wait";
  if (work.writing) return "write";
  if (work.title === t("durable.status.sending")) return "goes";
  if (thinks || !work.title) return "think";
  return PICTURES.find((each) => each === work.tool) ?? "work";
}

const NO_LOOK: HeinzelLook = {};
/** The room of the picture before the words. */
const BESIDE = "pl-[3.375rem]";

export function WorkingLine({
  sessionId,
  name,
  look = NO_LOOK,
  work,
  stopping,
  finishing = "",
}: {
  sessionId: string;
  name: string;
  look?: HeinzelLook;
  work: Work;
  stopping: boolean;
  /** What has begun to change something, and ends before the answer stops. */
  finishing?: string;
}) {
  const time = useClock(work);
  const thinks = useThinks(work);
  const doing = stopping
    ? finishing
      ? t("chat.stopping.first", { title: finishing })
      : t("chat.stopping")
    : work.behind
      ? t("chat.work.behind", { name })
      : work.writing
        ? t("chat.work.writing")
        : (!thinks && work.title) || t("chat.work.thinking");
  const line = (
    // The words give way at a narrow width, unless they say what one waits for; the step and the time always stay.
    <span className="flex min-w-0 flex-1 items-baseline">
      <span data-doing="" className={cn("min-w-0", !work.behind && "truncate")}>
        {doing}
      </span>
      <span data-elapsed="" className="shrink-0 whitespace-pre tabular-nums">
        {work.step > 0 && ` · ${t("chat.work.step", { step: String(work.step) })}`} · {time}
      </span>
    </span>
  );
  return (
    <div data-working-line="" className="relative min-w-0 text-sm text-muted-foreground">
      {/* Placed by a box of its own: the figure's own styles place what it holds. */}
      <span className="pointer-events-none absolute top-0 left-0">
        <HeinzelAtWork key={work.requestId} look={look} does={pictureOf(work, thinks, stopping)} since={work.began} />
      </span>
      {/* Said once to a screen reader; the line itself changes every second and is read when it is looked for. */}
      <span role="status" className="sr-only">
        {t("chat.work.for", { name })}
      </span>
      {work.turn && work.step > 0 ? (
        <Fold summary={line} className={BESIDE}>
          <StepList sessionId={sessionId} turnId={work.turn} step={work.step} />
        </Fold>
      ) : (
        <div className={cn("flex min-h-9 items-center", BESIDE)}>{line}</div>
      )}
    </div>
  );
}

/** Under an answer: how many steps it took and for how long, and the steps when they are asked for. */
export function StepsTaken({
  sessionId,
  turnId,
  steps,
  seconds,
  children,
}: {
  sessionId: string;
  turnId: string;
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
        <StepList sessionId={sessionId} turnId={turnId}>
          {children}
        </StepList>
      </Fold>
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
  dropped: "chat.steps.dropped",
};

function StepList({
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
