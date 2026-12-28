// All steps between two pieces of words, as one quiet line that opens where it stands: a row for each step, and between
// two of them how long the Heinzel thought. The line is never read out by itself; who goes to it hears it.
import { ChevronRight } from "lucide-react";
import { Fragment, useEffect, useId, useRef } from "react";
import type { SchemaAnswerPiece, SchemaDoneCall } from "@/api/schema";
import { Answer } from "@/chat/answer/Answer";
import { CallRow } from "@/chat/inside/done/CallRow";
import { showInChat } from "@/chat/showInChat";
import { cn } from "@/lib/utils";
import { useKeepsFocus, useOpened } from "./opened";
import { Reading } from "./Reading";
import { useCallsOf } from "./read";
import { useSay } from "./talk";
import { groupWords, thought } from "./words";

const ended = ({ at, seconds }: SchemaDoneCall) => (seconds == null ? null : Date.parse(at) + seconds * 1000);

/** The seconds before each call in which nothing ran; none after a call whose end nobody knows. */
export function pauses(calls: readonly SchemaDoneCall[]): Map<number, number> {
  const found = new Map<number, number>();
  let last: number | null = null;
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
}: Readonly<{ sessionId: string; turnId: string; piece: SchemaAnswerPiece; live: boolean }>) {
  const say = useSay();
  const read = useCallsOf(sessionId, turnId, live, `${piece.last}.${piece.running}`);
  const all = read.data;
  if (!all) return <Reading read={read} />;
  const paused = pauses(all);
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
  const place = useRef<HTMLDivElement>(null);
  const pressed = useRef(false);
  useEffect(() => {
    if (open && pressed.current) showInChat(place.current); // opened at the end of the talk, it is seen
    pressed.current = false;
  }, [open]);
  return (
    <div ref={place} data-steps={open ? "open" : "folded"} aria-live="off" className="min-w-0">
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls={open ? steps : undefined}
        onClick={() => {
          pressed.current = true;
          setOpen(!open);
        }}
        className="flex min-h-11 w-full min-w-0 items-center gap-1 rounded text-left text-xs text-muted-foreground hover:text-foreground pointer-fine:min-h-8"
      >
        <span className="min-w-0 [overflow-wrap:anywhere]">{groupWords(say, piece)}</span>
        <ChevronRight aria-hidden className={cn("size-3.5 shrink-0 text-icon", open && "rotate-90")} />
      </button>
      {open && (
        <div id={steps} className="mb-1 min-w-0 border-l border-border pl-3">
          <Steps {...props} />
        </div>
      )}
    </div>
  );
}
