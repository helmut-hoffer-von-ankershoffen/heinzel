// One quiet line under the person's own message (ADR 0157, canvas board 7): "Sending…", "Queued · after the one above",
// "Still answering…" for a turn another window or an earlier visit started, or "Not answered" for one that was left. A
// message that waits for a decision has `FailureLine` instead.
import { type MessageKey, t } from "@/i18n";

export type MessageStateKind = "sending" | "queued" | "answering" | "left";

const WORDS: Record<MessageStateKind, MessageKey> = {
  sending: "durable.status.sending",
  queued: "oneChat.queued",
  answering: "oneChat.answering",
  left: "oneChat.notAnswered",
};

export function MessageState({ kind }: { kind: MessageStateKind }) {
  return (
    <div
      role={kind === "queued" || kind === "answering" ? "status" : undefined}
      data-message-state={kind}
      className="flex text-xs text-muted-foreground"
    >
      {/* The auto margin keeps the line at the bubble's right edge. */}
      <span className="ml-auto">{t(WORDS[kind])}</span>
    </div>
  );
}
