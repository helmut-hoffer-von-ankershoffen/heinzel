// The quiet line above the message box while a Heinzel has something going on beside its answer: "Nele is running 2
// things", "Nele has 3 sub-Heinzels at work". It opens to each of them: its name, for how long, the newest thing it printed, and Stop. What ends while the
// list is open stays in it with a word about its end, so that no Stop moves away from under a finger.
import { ChevronRight, Loader2, Square } from "lucide-react";
import { type RefObject, useEffect, useId, useRef, useState } from "react";
import { clock } from "@/chat/WorkingLine";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { useAtWork, type Work } from "./works";

/** Seconds since the beginning, renewed every second while something goes on. */
function useSeconds(running: boolean): (since: string) => string {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!running) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [running]);
  return (since) => clock((now - Date.parse(since)) / 1000);
}

function summary(name: string, running: Work[]): string {
  const [only] = running;
  if (!only) return t("atWork.none");
  const helpers = running.filter(({ kind }) => kind === "helper").length;
  const commands = running.length - helpers;
  if (running.length === 1) return t(helpers ? "atWork.oneHelper" : "atWork.one", { title: only.title });
  if (helpers === 0) return t("atWork.many", { name, count: commands });
  if (commands === 0) return t("atWork.helpers", { name, count: helpers });
  return t("atWork.mixed", {
    helpers: t(helpers === 1 ? "atWork.helper1" : "atWork.helperN", { count: helpers }),
    commands: t(commands === 1 ? "atWork.command1" : "atWork.commandN", { count: commands }),
  });
}

export function AtWork({
  sessionId,
  name,
  newest,
  answering,
  field,
  listed = false,
}: Readonly<{
  sessionId: string;
  name: string;
  /** The newest message: after each answer it is asked again. */
  newest: string;
  answering: boolean;
  /** Takes the keyboard when the last thing ends under it. */
  field: RefObject<HTMLElement | null>;
  /** Only the list, open, as in "Look inside", whose heading says what it is. */
  listed?: boolean;
}>) {
  const { running: now, ended, stop } = useAtWork(sessionId, newest, answering);
  const running = now.toSorted((one, other) => Number(other.waited) - Number(one.waited)); // what holds it up comes first
  const [open, setOpen] = useState(listed);
  // Which stood in the open list; those that end meanwhile stay where they are.
  const [stood, setStood] = useState<string[]>([]);
  const [stopping, setStopping] = useState<ReadonlySet<string>>(new Set());
  const list = useId();
  const byKeyboard = useRef(false);
  const since = useSeconds(running.length > 0);

  const all = new Map([...ended, ...running].map((one) => [one.id, one]));
  const fresh = running.filter(({ id }) => !stood.includes(id)).map(({ id }) => id);
  if (open && fresh.length > 0) setStood([...stood, ...fresh]);
  const shown = open ? [...stood, ...fresh].flatMap((id) => all.get(id) ?? []) : [];
  const gone = running.length === 0 && shown.length === 0;
  useEffect(() => {
    if (!gone || !byKeyboard.current) return;
    byKeyboard.current = false;
    field.current?.focus({ preventScroll: true });
  }, [gone, field]);
  if (gone) return null;

  const halt = async (work: Work) => {
    setStopping((now) => new Set([...now, work.id]));
    await stop.mutateAsync(work).catch(() => undefined);
    setStopping((now) => new Set([...now].filter((id) => id !== work.id)));
  };
  const toggle = () => {
    setStood(open ? [] : running.map(({ id }) => id));
    setOpen(!open);
  };
  const [only] = running;
  const stopButton = (work: Work, words: boolean) => (
    <Button
      type="button"
      variant="ghost"
      data-pane-action
      disabled={stopping.has(work.id)}
      aria-label={t("atWork.stopIt", { title: work.title })}
      onClick={(event) => {
        byKeyboard.current = event.detail === 0;
        void halt(work);
      }}
      className={cn("shrink-0 gap-1.5 px-2 font-normal", !words && "text-muted-foreground")}
    >
      <Square aria-hidden className="size-3! fill-current text-icon" />
      {t(stopping.has(work.id) ? "atWork.stopping" : "atWork.stop")}
    </Button>
  );
  return (
    // Where both don't fit, as with a keyboard open in landscape, this gets shorter and scrolls, never the message box.
    <section
      aria-label={t("atWork.label", { name })}
      className={cn("flex flex-col", !listed && "min-h-0 shrink-[999] overflow-y-auto border-b border-border")}
    >
      {!listed && (
        <div className="flex min-w-0 shrink-0 items-center pr-1">
          <NavRow
            aria-expanded={open}
            aria-controls={open ? list : undefined}
            onClick={toggle}
            className="min-w-0 flex-1 gap-2 rounded-none pl-3 text-muted-foreground pointer-fine:min-h-9"
          >
            <Loader2
              aria-hidden
              className={cn("size-3.5 shrink-0", running.length > 0 ? "motion-safe:animate-spin" : "invisible")}
            />
            <span className="min-w-0 truncate">{summary(name, running)}</span>
            {running.length === 1 && only && <span className="shrink-0 tabular-nums">{since(only.started)}</span>}
            <ChevronRight aria-hidden className={cn("size-3.5 shrink-0 text-icon", open && "rotate-90")} />
          </NavRow>
          {!open && running.length === 1 && only && stopButton(only, false)}
        </div>
      )}
      {open && (
        <ul id={list} className="min-h-0 overflow-y-auto pb-1">
          {shown.map((work) => (
            <li
              key={work.id}
              data-at-work={work.ended ? "ended" : "running"}
              className="flex items-center gap-2 pr-1 pl-3"
            >
              <span className="min-w-0 flex-1 py-1.5">
                <span className="block break-words text-sm">{work.title}</span>
                <span className="flex min-w-0 items-baseline gap-2 text-xs text-muted-foreground">
                  {work.kind === "helper" && <span className="shrink-0">{t("atWork.isHelper")}</span>}
                  {!work.ended && <span className="shrink-0 tabular-nums">{since(work.started)}</span>}
                  <span className={cn("min-w-0 truncate", !work.ended && work.kind === "command" && "font-mono")}>
                    {work.newest}
                  </span>
                </span>
                {work.found && <span className="line-clamp-2 break-words text-xs">{work.found}</span>}
              </span>
              {!work.ended && stopButton(work, true)}
            </li>
          ))}
        </ul>
      )}
      {stop.isError && (
        <p role="alert" className="px-3 pb-2 text-sm">
          {t("atWork.failed", { reason: reasonOf(stop.error) })}
        </p>
      )}
    </section>
  );
}
