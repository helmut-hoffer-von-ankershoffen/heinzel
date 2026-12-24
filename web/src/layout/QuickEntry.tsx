// The menu bar quick entry: the app's Heinzel, one field, the Heinzel it goes to and Send. Return sends, Shift-Return
// adds a line, Escape closes the panel. The Electron menu bar panel draws it; the Mac app has a native twin with the
// same rules (quickEntryModel.ts).

import { ArrowUp, Loader2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useHeinzelSessions } from "@/api/queries";
import { HeinzelSwarm } from "@/components/HeinzelSwarm";
import { Button } from "@/components/ui/button";
import {
  defaultRecipient,
  keyAction,
  type QuickEntryState,
  rememberedRecipient,
  rememberRecipient,
  sendQuickEntry,
  settle,
} from "./quickEntryModel";

const MAX_SCALARS = 32_000;
/** hz has the message: there is nothing to send again, and the chat can be opened. */
const DELIVERED: ReadonlySet<QuickEntryState["kind"]> = new Set(["sent", "working", "replied"]);

export function QuickEntry({
  onOpenChat,
  onClose,
  send = sendQuickEntry,
}: {
  onOpenChat: (sessionId: string) => void;
  onClose: () => void;
  send?: typeof sendQuickEntry;
}) {
  const sessions = useHeinzelSessions(true, 60_000);
  const roster = (sessions.data?.sessions ?? []).filter((item) => item.state !== "retired");
  const [recipient, setRecipient] = useState<string | null>(null);
  const [text, setText] = useState("");
  // The request in flight or waiting for a safe retry: its recipient and text stay fixed until it is resolved.
  const [pending, setPending] = useState<{ id: string; sessionId: string; text: string } | null>(null);
  const [state, setState] = useState<QuickEntryState>({ kind: "composing" });
  // True from Send until the reply (or its failure): "Sent" shows while the reply still runs.
  const [running, setRunning] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const pickerId = useId();
  const statusId = useId();

  useEffect(() => {
    if (pending || (recipient && roster.some((item) => item.session_id === recipient))) return;
    const choice = defaultRecipient(roster, rememberedRecipient());
    if (choice !== recipient) setRecipient(choice);
  }, [roster, recipient, pending]);
  useEffect(() => field.current?.focus(), []);

  const target = pending?.sessionId ?? recipient;
  const name = roster.find((item) => item.session_id === target)?.name ?? "a Heinzel";
  const trimmed = text.trim();
  const canSend =
    !running &&
    !DELIVERED.has(state.kind) &&
    target !== null &&
    (pending !== null || (trimmed.length > 0 && [...text].length <= MAX_SCALARS));

  const start = async () => {
    if (!canSend || !target) return;
    const request = pending ?? { id: crypto.randomUUID(), sessionId: target, text };
    setPending(request);
    setState({ kind: "sending" });
    setRunning(true);
    let delivered = false;
    const outcome = await send({
      sessionId: request.sessionId,
      requestId: request.id,
      text: request.text,
      onDelivered: () => {
        delivered = true;
        rememberRecipient(request.sessionId);
        setText("");
        setState({ kind: "sent" });
      },
    });
    setRunning(false);
    setState(settle(outcome, delivered));
    // Rejected: nothing was taken, so the draft is free again. Otherwise keep the request for Open chat or a retry.
    if (outcome === "rejected") setPending(null);
  };

  const reset = () => {
    setPending(null);
    setText("");
    setState({ kind: "composing" });
    field.current?.focus();
  };

  const status =
    state.kind === "sending"
      ? "Sending…"
      : state.kind === "sent"
        ? `Sent to ${name}.`
        : state.kind === "working"
          ? `Sent. ${name} is still working on it.`
          : state.kind === "replied"
            ? `Sent. ${name} replied.`
            : state.kind === "failed"
              ? `Not sent. ${state.message}`
              : "";

  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: Escape closes the panel from any control inside it
    <div
      className="space-y-2 rounded-xl border border-border bg-background/60 p-3"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          onClose();
        }
      }}
    >
      <div className="flex items-start gap-2.5">
        <span className="shrink-0" aria-hidden="true">
          <HeinzelSwarm className="size-7" />
        </span>
        <textarea
          ref={field}
          aria-label="Message to a Heinzel"
          aria-describedby={statusId}
          placeholder="What can I help you with?"
          rows={2}
          value={pending && state.kind !== "composing" ? pending.text : text}
          disabled={pending !== null}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            const action = keyAction({
              key: event.key,
              shiftKey: event.shiftKey,
              altKey: event.altKey,
              metaKey: event.metaKey,
              ctrlKey: event.ctrlKey,
              isComposing: event.nativeEvent.isComposing,
            });
            if (action === "send") {
              event.preventDefault();
              void start();
            }
          }}
          className="max-h-36 min-h-11 flex-1 resize-none bg-transparent text-sm outline-none placeholder:text-muted-foreground"
        />
      </div>
      <div className="flex items-center gap-2">
        <label htmlFor={pickerId} className="text-xs text-muted-foreground">
          Send to
        </label>
        <select
          id={pickerId}
          className="min-h-11 min-w-0 flex-1 truncate rounded-md border border-border bg-background px-2 text-sm"
          value={target ?? ""}
          disabled={pending !== null || roster.length === 0}
          onChange={(event) => setRecipient(event.target.value || null)}
        >
          {roster.length === 0 && (
            <option value="">{sessions.isPending ? "Loading Heinzels…" : "No Heinzels yet"}</option>
          )}
          {roster.map((item) => (
            <option key={item.session_id} value={item.session_id}>
              {item.name}
            </option>
          ))}
        </select>
        <Button
          type="button"
          size="icon"
          className="size-11 shrink-0"
          aria-label={pending && state.kind === "failed" ? "Retry sending" : "Send"}
          title="Send (Return)"
          disabled={!canSend}
          onClick={() => void start()}
        >
          {running ? <Loader2 className="animate-spin" aria-hidden="true" /> : <ArrowUp aria-hidden="true" />}
        </Button>
      </div>
      <div className="flex min-h-6 flex-wrap items-center gap-2 text-xs">
        <p id={statusId} role="status" className={state.kind === "failed" ? "flex-1 text-warn" : "flex-1"}>
          {status}
        </p>
        {pending && (DELIVERED.has(state.kind) || (state.kind === "failed" && !running)) && (
          <Button type="button" variant="ghost" className="min-h-11 px-1" onClick={() => onOpenChat(pending.sessionId)}>
            Open chat
          </Button>
        )}
        {!running && pending && state.kind !== "composing" && (
          <Button type="button" variant="ghost" className="min-h-11 px-1" onClick={reset}>
            {state.kind === "failed" ? "Discard" : "New message"}
          </Button>
        )}
      </div>
    </div>
  );
}
