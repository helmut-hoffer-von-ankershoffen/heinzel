// What a Heinzel said and did on the way to an answer: its words and the groups of its steps, in the order in which they
// came. While the answer is worked on they stand above the line that says what goes on, and later above the last words.
import { useLayoutEffect, useRef, useState } from "react";
import type { SchemaAnswerDid } from "@/api/schema";
import { Answer } from "@/chat/answer/Answer";
import type { Work } from "@/chat/WorkingLine";
import { Group } from "./Group";
import { useLooksAtOnce, useSoFar } from "./read";
import { Talk } from "./talk";

function Pieces({
  sessionId,
  turnId,
  did,
  live = false,
}: Readonly<{ sessionId: string; turnId: string; did: SchemaAnswerDid; live?: boolean }>) {
  return (did.pieces ?? []).map((piece, at) => (
    // biome-ignore lint/suspicious/noArrayIndexKey: a piece keeps its place, new ones come at the end
    <div key={at} data-piece="" className="min-w-0">
      {piece.said && <Answer sessionId={sessionId} messageId="" text={piece.said} />}
      {piece.first > 0 && <Group sessionId={sessionId} turnId={turnId} piece={piece} live={live} />}
    </div>
  ));
}

/** Above the last words of an answer that is there, and under the words of a person whose answer broke off. */
export function StepsOf({
  sessionId,
  message: { turn_id, did },
}: Readonly<{ sessionId: string; message: { turn_id?: string | null; did?: SchemaAnswerDid | null } }>) {
  const turnId = turn_id || did?.turn;
  if (!turnId || !did?.pieces?.length) return null;
  return (
    <Talk value={did.language}>
      <div data-did="" className="mb-1 min-w-0 space-y-1">
        <Pieces sessionId={sessionId} turnId={turnId} did={did} />
      </div>
    </Talk>
  );
}

/**
 * Words that were written as an answer, and then a step came after them: they stay until they stand among the pieces.
 * An answer hz took back goes with the next look.
 */
function useLeaving(text: string | null, asked: number): string {
  const [leaving, setLeaving] = useState({ text: "", since: 0 });
  const last = useRef(text);
  useLayoutEffect(() => {
    if (last.current && !text) setLeaving({ text: last.current, since: Date.now() });
    last.current = text;
  }, [text]);
  return text || asked > leaving.since ? "" : leaving.text;
}

/** The same of an answer that is being worked on; `text` is what is written of its words so far. */
export function StepsSoFar({
  sessionId,
  work,
  text,
  onGrown,
}: Readonly<{ sessionId: string; work: Work; text: string | null; onGrown: () => void }>) {
  const { did, asked } = useSoFar(sessionId, work);
  useLooksAtOnce(sessionId, work, text !== null);
  const leaving = useLeaving(text, asked);
  const grown = JSON.stringify(did?.pieces ?? "").length + leaving.length;
  // biome-ignore lint/correctness/useExhaustiveDependencies: whenever there is more to see
  useLayoutEffect(() => {
    if (grown) onGrown();
  }, [grown]);
  const pieces = did?.pieces ?? [];
  if (!work.turn || (!pieces.length && !leaving)) return null;
  return (
    <Talk value={did?.language ?? "English"}>
      {/* Each sentence is read out once, when it comes; the groups say nothing by themselves. */}
      <div data-did="" aria-live="polite" aria-relevant="additions" className="mb-1 min-w-0 space-y-1">
        {did && <Pieces sessionId={sessionId} turnId={work.turn} did={did} live />}
        {leaving && <Answer sessionId={sessionId} messageId="" text={leaving} />}
      </div>
    </Talk>
  );
}
