// The message box on the page of the Heinzels: say what you want done, and it goes to the Heinzel you talked to last.
// With none yet, the first message makes one: hz picks a name and a look, and its chat opens and sends the words.
// Nothing to choose first, no command to copy.
import { useQueryClient } from "@tanstack/react-query";
import { SendHorizontal } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { keys } from "@/api/keys";
import { StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { START_LOOK, SUGGESTED_NAMES } from "@/heinzel/surprise";
import { t } from "@/i18n";
import { useComposerFocus, useOpenChat } from "@/lib/chatIntent";
import { rememberHeinzel } from "./defaultHeinzel";
import { COMPOSER_LENGTH, queueDurableSend } from "./durableDraft";
import { readSession } from "./sessionQuery";
import { makeFirstHeinzel, settleFirstHeinzel } from "./startRequest";

export function MessageBox({
  to,
  focuses = false,
}: {
  to: { session_id: string; name: string } | null;
  /** It is the chat's own box: New Chat puts the cursor here. */
  focuses?: boolean;
}) {
  const client = useQueryClient();
  const openChat = useOpenChat();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const sending = useRef(false);
  const field = useId();
  const input = useRef<HTMLTextAreaElement>(null);
  useComposerFocus(input, focuses);
  // Words nobody has sent yet hold off the reload an automatic update needs.
  useEffect(() => registerReloadHold(() => text.trim() !== ""), [text]);

  /** With the first letter its conversation is read, so that the words need not wait for that once they are sent. */
  const type = (now: string) => {
    if (to && !text && now) {
      const { session_id } = to;
      void client.prefetchQuery({ queryKey: keys.heinzel.session(session_id), queryFn: () => readSession(session_id) });
    }
    setText(now);
  };

  const send = async () => {
    const message = text.trim();
    if (!message || sending.current) return;
    sending.current = true;
    setBusy(true);
    setFailed(false);
    try {
      const sessionId = to?.session_id ?? (await makeFirstHeinzel(client, SUGGESTED_NAMES[0], START_LOOK));
      // The first one's request stays open until its chat has the words, so sending again never makes a second.
      if (queueDurableSend(sessionId, message, "typed") === "failed") throw new Error("The message could not be kept.");
      settleFirstHeinzel();
      rememberHeinzel(sessionId);
      setText("");
      openChat(sessionId);
      if (!to) void client.invalidateQueries({ queryKey: keys.heinzel.sessions });
    } catch {
      setFailed(true);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };

  return (
    <form
      className="flex max-w-2xl flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      <label htmlFor={field} className="text-xl font-semibold">
        {focuses && !to && <span className="sr-only">{t("messageBox.first")}: </span>}
        {t("messageBox.label")}
      </label>
      <StableTextarea
        id={field}
        ref={input}
        aria-describedby={to ? undefined : `${field}-help`}
        value={text}
        maxLength={COMPOSER_LENGTH}
        rows={3}
        grows
        readOnly={busy}
        onValue={type}
        onKeyDown={(event) => {
          // Enter sends, as in every chat of the app; Shift+Enter starts a new line.
          if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
          event.preventDefault();
          void send();
        }}
        className="w-full resize-none rounded-lg border border-border bg-card p-3 text-base"
      />
      {!to && (
        <p id={`${field}-help`} className="text-sm text-muted-foreground">
          {t("messageBox.help")}
        </p>
      )}
      {failed && (
        <p role="alert" className="text-sm">
          {t("messageBox.failed")}
        </p>
      )}
      <Button
        type="submit"
        variant="solid"
        disabled={busy || !text.trim()}
        className="h-auto min-h-11 max-w-full self-start whitespace-normal text-left"
      >
        <SendHorizontal aria-hidden />
        {to ? t("messageBox.sendTo", { name: to.name }) : t("messageBox.send")}
      </Button>
    </form>
  );
}
