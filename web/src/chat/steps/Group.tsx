// All steps between two pieces of words, as one quiet line that opens where it stands: a row for each step, and between
// two of them, and before the first one, how long the Heinzel thought. The line is never read out by itself; who goes to it hears it.

import { ChevronRight } from "lucide-react";
import { Fragment, useEffect, useId } from "react";
import type { SchemaAnswerPiece, SchemaDoneCall } from "@/api/schema";
import { useThere } from "@/api/there";
import { Answer } from "@/chat/answer/Answer";
import { CallRow } from "@/chat/inside/done/CallRow";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useKeepsFocus, useOpened } from "./opened";
import { Reading } from "./Reading";
import { useCallsOf } from "./read";
import { useShown } from "./shown";
import { useSay } from "./talk";
import { groupWords, thought } from "./words";

/** When the answer went on: what a step started may take longer than that. */
const ended = ({ at, seconds, waited = seconds }: SchemaDoneCall) =>
  waited == null ? null : Date.parse(at) + waited * 1000;

/**
 * The seconds before each call in which nothing ran, the first one counted from `began`; none after a call whose end
 * nobody knows.
 */
export function pauses(calls: readonly SchemaDoneCall[], began: string | null = null): Map<number, number> {
  const found = new Map<number, number>();
  let last: number | null = began === null ? null : Date.parse(began);
  for (const call of calls) {
    if (last !== null) found.set(call.id, (Date.parse(call.at) - last) / 1000);
    const end = ended(call);
    last = end === null ? null : Math.max(last ?? end, end);
  }
  return found;
}

function Steps({
  sessionId,
  turnId,
  piece,
  live,
  onRead,
}: Readonly<{ sessionId: string; turnId: string; piece: SchemaAnswerPiece; live: boolean; onRead: () => void }>) {
  const say = useSay();
  const read = useCallsOf(sessionId, turnId, live, `${piece.last}.${piece.running}`);
  const there = Boolean(read.data);
  useEffect(() => {
    if (there) onRead();
  }, [there, onRead]);
  if (!read.data) return <Reading read={read} />;
  const { calls: all, began } = read.data;
  const paused = pauses(all, began);
  const mine = all.filter(({ id }) => id >= piece.first && id <= piece.last);
  return (
    <ul className="flex flex-col">
      {mine.map((call) => {
        const waited = thought(say, paused.get(call.id) ?? 0);
        return (
          <Fragment key={call.id}>
            {waited && <li className="pl-7 text-xs text-muted-foreground">{waited}</li>}
            {call.said && (
              <li className="py-1 pl-7">
                <Answer sessionId={sessionId} messageId="" text={call.said} />
              </li>
            )}
            <CallRow sessionId={sessionId} call={call} live={live} />
          </Fragment>
        );
      })}
    </ul>
  );
}

export function Group(props: Readonly<{ sessionId: string; turnId: string; piece: SchemaAnswerPiece; live: boolean }>) {
  const { sessionId, turnId, piece } = props;
  const say = useSay();
  const key = `${sessionId}.${turnId}.${piece.first}`;
  const [open, setOpen] = useOpened(key);
  const button = useKeepsFocus(key);
  const steps = useId();
  const { place, pressed, read } = useShown<HTMLDivElement>(open);
  // What went into a step and came back is read only where the Heinzel lives (ADR 0243).
  const elsewhere = useThere(sessionId) !== undefined;
  if (elsewhere)
    return (
      <p data-steps="there" aria-live="off" className="min-w-0 py-1 text-xs text-muted-foreground">
        {groupWords(say, piece)}
      </p>
    );
  return (
    <div ref={place} data-steps={open ? "open" : "folded"} aria-live="off" className="min-w-0">
      <Button
        ref={button}
        type="button"
        variant="ghost"
        aria-expanded={open}
        aria-controls={open ? steps : undefined}
        onClick={() => {
          pressed();
          setOpen(!open);
        }}
        className="h-auto min-h-11 w-full min-w-0 justify-start gap-1 rounded px-0 text-left font-normal text-xs text-muted-foreground hover:bg-transparent hover:text-foreground pointer-fine:min-h-8 [&_svg]:size-3.5"
      >
        <span className="min-w-0 [overflow-wrap:anywhere]">{groupWords(say, piece)}</span>
        <ChevronRight aria-hidden className={cn("size-3.5 shrink-0 text-icon", open && "rotate-90")} />
      </Button>
      {open && (
        <div id={steps} className="my-1 min-w-0 border-l border-border pl-3">
          <Steps {...props} onRead={read} />
        </div>
      )}
    </div>
  );
}
