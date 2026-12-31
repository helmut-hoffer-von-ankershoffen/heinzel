// One quiet line under the person's own message (ADR 0157, canvas board 7): "Sending…", "Queued · after the one above",
// or "Still answering…" for a turn another window or an earlier visit started. What was sent while an answer was on its
// way says that the Heinzel reads it at its next step, and then that it did, or that a Stop came first (ADR 0157). One that could
// not go before something new came waits for the person. A message that waits for a decision has
// `FailureLine` instead, and one that was left has `LeftMessage`.
import { type MessageKey, t } from "@/i18n";

export type MessageStateKind = "sending" | "queued" | "answering" | "meanwhile" | "held" | "unseen" | "takenIn";

const WORDS: Record<MessageStateKind, MessageKey> = {
  sending: "durable.status.sending",
  queued: "oneChat.queued",
  answering: "oneChat.answering",
  meanwhile: "oneChat.meanwhile",
  held: "oneChat.held",
  unseen: "oneChat.waitsForYou",
  takenIn: "oneChat.takenIn",
};

export function MessageState({ kind }: { kind: MessageStateKind }) {
  return (
    <div
      role={kind === "sending" ? undefined : "status"}
      data-message-state={kind}
      className="flex text-xs text-muted-foreground"
    >
      {/* The auto margin keeps the line at the bubble's right edge. */}
      <span className="ml-auto">{t(WORDS[kind])}</span>
    </div>
  );
}
