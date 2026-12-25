// Why a message that was left got no answer. hz records that it was left, not why, so this tab keeps the sentence it
// showed: over a reload, never on disk, and gone when the person signs out. By the message's own id, so that a reason
// can stand under no other message.
import { LEFT_REASONS, writingStopped } from "@/lib/keptDrafts";

type Kept = { session: string; id: string; reason: string };
/** The latest ones; an older message says only that it was not answered. */
const MOST = 50;

function read(): Kept[] {
  try {
    const saved: unknown = JSON.parse(sessionStorage.getItem(LEFT_REASONS) ?? "[]");
    if (!Array.isArray(saved)) return [];
    return saved.filter(
      (one): one is Kept =>
        !!one && typeof one.session === "string" && typeof one.id === "string" && typeof one.reason === "string",
    );
  } catch {
    return [];
  }
}

export function keepLeftReason(session: string, id: string, reason: string | undefined): void {
  const others = read().filter((one) => one.session !== session || one.id !== id);
  try {
    if (writingStopped()) sessionStorage.removeItem(LEFT_REASONS);
    else
      sessionStorage.setItem(
        LEFT_REASONS,
        JSON.stringify((reason ? [...others, { session, id, reason }] : others).slice(-MOST)),
      );
  } catch {
    // No storage, or a full one: the line says only that there was no answer.
  }
}

export const leftReason = (session: string, id: string): string | undefined =>
  read().find((one) => one.session === session && one.id === id)?.reason;
