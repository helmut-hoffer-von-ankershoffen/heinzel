// The person sent a message that could not go yet, and went on to another chat of this page (ADR 0157). It still goes
// into the answer that runs there. Once that answer has ended there is one the person has not seen: then the message
// stays, and its chat shows it with "Send now" and "Take back" when they come back.
import type { QueryClient } from "@tanstack/react-query";
import { authorityEpoch } from "@/api/token";
import { messagesOf } from "@/chat/durableDraft";
import { handOver, takenBack } from "@/chat/handOver";
import { entryOf, flyingNow, keepMessage } from "@/chat/keptMessages";
import { firstOf, lost, nextStep, refused, whatCame } from "@/chat/outbox";
import { readChat } from "@/chat/there/readThere";
import { fetchTurnState } from "@/chat/UncertainTurnRecovery";

/** So long it looks after them: until then the answer has begun, or something is wrong that the person has to see. */
const CARRY_MS = 60_000;
const LOOK_MS = 500;
const pause = () => new Promise((done) => setTimeout(done, LOOK_MS));

const open = new Map<string, number>();
/** This chat is on the screen, and sends for itself; what comes back says that it was left. */
export function onScreen(sessionId: string): () => void {
  open.set(sessionId, (open.get(sessionId) ?? 0) + 1);
  return () => void open.set(sessionId, (open.get(sessionId) ?? 1) - 1);
}

const NOTHING: ReadonlySet<string> = new Set();

export async function carry(client: QueryClient, sessionId: string, authority: number): Promise<void> {
  const until = Date.now() + CARRY_MS;
  const goesOn = () => authorityEpoch() === authority && !open.get(sessionId) && Date.now() < until;
  await Promise.resolve(); // React takes a chat away and puts it back in one go
  while (goesOn()) {
    try {
      const again = await step(client, sessionId, authority, goesOn);
      if (!again) return;
    } catch {
      // The line is bad: once more in a moment.
    }
    await pause();
  }
}

/** One look, and one message at most; false when there is nothing left to do here. */
async function step(
  client: QueryClient,
  sessionId: string,
  authority: number,
  goesOn: () => boolean,
): Promise<boolean> {
  const kept = messagesOf(sessionId);
  const first = firstOf(kept?.outbox);
  if (!kept || !first || first.refused || first.lost || first.seen?.stop) return false;
  const flying = [kept.pending, ...(kept.meanwhile ?? [])].some((each) => each && flyingNow().has(each.request_id));
  if (flying) return true;
  if (kept.pending && !kept.pending.accepted) return false; // it did not get there, and stands before this one
  const record = await readChat(client, sessionId);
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
  if ((way !== "joins" && way !== "goes") || !goesOn()) return false;
  const id = first.request_id;
  const request = way === "joins" ? { ...first, steers: true } : first;
  // Taken back in another window while hz was asked: then it is gone.
  if (!entryOf(sessionId, id)) return true;
  const outcome = handOver(sessionId, request, authority); // it is on its way before it is kept as such
  keepMessage(sessionId, id, "meanwhile", request);
  const result = await outcome;
  if (authorityEpoch() !== authority) return false;
  if (!entryOf(sessionId, id)) await takenBack(sessionId, id, authority);
  else if (result.what === "taken") keepMessage(sessionId, id, "meanwhile", { ...request, accepted: true });
  else if (result.what === "kept") keepMessage(sessionId, id);
  else {
    const [stands] = result.what === "lost" ? lost({}, request) : refused({}, request, result.reason);
    keepMessage(sessionId, id, "outbox", stands);
  }
  return true;
}
