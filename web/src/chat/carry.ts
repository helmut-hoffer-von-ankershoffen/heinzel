// The person sent a message that could not go yet, and went on to another chat of this page (ADR 0157). It still goes
// into the answer that runs there. Once that answer has ended there is one the person has not seen: then the message
// stays, and its chat shows it with "Send now" and "Take back" when they come back.
import type { QueryClient } from "@tanstack/react-query";
import { authorityEpoch } from "@/api/token";
import { messagesOf } from "@/chat/durableDraft";
import { handOver, takenBack } from "@/chat/handOver";
import { type DurableRequest, entryOf, flyingNow, keepMessage } from "@/chat/keptMessages";
import { firstOf, lost, nextStep, refused, whatCame } from "@/chat/outbox";
import { readChat } from "@/chat/there/readThere";
import { fetchTurnState } from "@/chat/UncertainTurnRecovery";

/** So long it looks after them: until then the answer has begun, or something is wrong that the person has to see. */
const CARRY_MS = 60_000;
const LOOK_MS = 500;
const pause = () => new Promise((done) => setTimeout(done, LOOK_MS));

const open = new Map<string, number>();
// Opening a chat retires its previous delivery loop, even if it is closed again before a slow read finishes.
const carrying = new Map<string, symbol>();
/** This chat is on the screen, and sends for itself; what comes back says that it was left. */
export function onScreen(sessionId: string): () => void {
  carrying.delete(sessionId);
  open.set(sessionId, (open.get(sessionId) ?? 0) + 1);
  return () => void open.set(sessionId, (open.get(sessionId) ?? 1) - 1);
}

const NOTHING: ReadonlySet<string> = new Set();

export async function carry(
  client: QueryClient,
  sessionId: string,
  authority: number,
  leaving: DurableRequest[],
): Promise<void> {
  const ids = new Set(leaving.filter((each) => !each.held).map((each) => each.request_id));
  if (!ids.size) return;
  const until = Date.now() + CARRY_MS;
  const visit = Symbol();
  carrying.set(sessionId, visit);
  const goesOn = () =>
    carrying.get(sessionId) === visit && authorityEpoch() === authority && !open.get(sessionId) && Date.now() < until;
  try {
    await Promise.resolve(); // React takes a chat away and puts it back in one go
    while (goesOn()) {
      try {
        const again = await step(client, sessionId, authority, goesOn, ids);
        if (!again) return;
      } catch {
        // The line is bad: once more in a moment.
      }
      await pause();
    }
  } finally {
    if (carrying.get(sessionId) === visit) carrying.delete(sessionId);
  }
}

/** One look, and one message at most; false when there is nothing left to do here. */
async function step(
  client: QueryClient,
  sessionId: string,
  authority: number,
  goesOn: () => boolean,
  ids: Set<string>,
): Promise<boolean> {
  const firstInLine = (outbox?: DurableRequest[]) => firstOf(outbox?.filter((each) => ids.has(each.request_id)));
  const kept = messagesOf(sessionId);
  const first = firstInLine(kept?.outbox);
  if (!kept || !first || first.refused || first.lost || first.seen?.stop) return false;
  const flying = [kept.pending, ...(kept.meanwhile ?? [])].some((each) => each && flyingNow().has(each.request_id));
  if (flying) return true;
  if (kept.pending && !kept.pending.accepted) return false; // it did not get there, and stands before this one
  const record = await readChat(client, sessionId);
  if (!goesOn()) return false;
  const head = record.queue_head;
  // Nobody looks at this chat: an answer that is there now is none that the person has seen, whoever it was for.
  const came = whatCame({ seen: first.seen && { ...first.seen, behind: [] } }, record, NOTHING, first.seen?.cards);
  if (came || !head || record.messages?.some((each) => each.id === first.request_id)) return false;
  const turn = await fetchTurnState(sessionId, head.id, authority);
  if (turn.status === "pending") return true; // hz is about to begin
  const way = nextStep(
    first,
    {
      ...{ read: true, answering: turn.running === true, stopping: false, flying: false, failed: !turn.running },
      ...{ own: kept.pending !== null, before: false, held: false, blocked: false },
    },
    came,
  );
  if (!goesOn()) return false;
  if (way === "holds") {
    // Skip only for this visit. The message stays on disk for Send now or Take back.
    ids.delete(first.request_id);
    return ids.size > 0;
  }
  if (way !== "joins" && way !== "goes") return false;
  if (firstInLine(messagesOf(sessionId)?.outbox)?.request_id !== first.request_id) return false;
  return deliver(sessionId, way === "joins" ? { ...first, steers: true } : first, authority);
}

async function deliver(sessionId: string, request: DurableRequest, authority: number): Promise<boolean> {
  const id = request.request_id;
  // The read above may have outlived a withdrawal, a Stop, or a handover in a different window. Only the window
  // that queued these words can send them automatically, and only while they are still first in the same outbox.
  const entry = entryOf(sessionId, id);
  if (!entry?.mine || entry.place !== "outbox" || flyingNow().has(id)) return false;
  if (entry.request.held || entry.request.refused || entry.request.lost || entry.request.accepted) return false;
  const outcome = handOver(sessionId, request, authority);
  keepMessage(sessionId, id, "meanwhile", request);
  const result = await outcome;
  if (authorityEpoch() !== authority) return false;
  const current = entryOf(sessionId, id);
  if (!current) await takenBack(sessionId, id, authority);
  else if (!current.mine || current.place !== "meanwhile" || current.request.accepted) return false;
  else if (result.what === "taken") keepMessage(sessionId, id, "meanwhile", { ...current.request, accepted: true });
  else if (result.what === "kept") keepMessage(sessionId, id);
  else {
    const [stands] = result.what === "lost" ? lost({}, current.request) : refused({}, current.request, result.reason);
    keepMessage(sessionId, id, "outbox", stands);
  }
  return true;
}
