// The box to say what you want done, on the page of the Heinzels, on the page of one and at the first start. It goes to
// `to`, and its chat opens with the words. Without `to` they are for a new one: hz picks a name and a look, and it is
// made only at the first message or example, so nothing is left behind by somebody who only looked. Three examples show
// what can be asked: a press on one is the order, done at once, and its page shows it with an Undo.
import { useQueryClient } from "@tanstack/react-query";
import { MessageCircle, SendHorizontal } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { keys } from "@/api/keys";
import { StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { type Example, examplesFor } from "@/heinzel/examples";
import { beginWith } from "@/heinzel/jobs/queries";
import { Figure } from "@/heinzel/LookEditor";
import { type Look, START_LOOK, SUGGESTED_NAMES } from "@/heinzel/surprise";
import { useFirstWrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";
import { useComposerFocus, useOpenChat } from "@/lib/chatIntent";
import { cn } from "@/lib/utils";
import { rememberHeinzel } from "./defaultHeinzel";
import { COMPOSER_LENGTH, prefillDurableDraft, queueDurableSend } from "./durableDraft";
import { readSession } from "./sessionQuery";
import { makeFirstHeinzel, settleFirstHeinzel } from "./startRequest";
import { usePasteLimit } from "./usePasteLimit";
import { WrongAiLine } from "./WrongAiLine";

/** Before the first Heinzel is made: the AI it would answer with waits for a sign-in. */
function FirstWrongAi() {
  const wrong = useFirstWrongAi();
  return wrong && <WrongAiLine wrong={wrong} settings="?settings=ai" name={t("wrongAi.first")} />;
}

const FIRST = { name: SUGGESTED_NAMES[0], look: START_LOOK };

export function MessageBox({
  to,
  fresh = FIRST,
  label,
  hint,
  examples = to ? [] : examplesFor(),
  drafts = false,
  focuses = false,
  opened = false,
}: {
  to: { session_id: string; name: string } | null;
  /** Who is made when there is no `to`. */
  fresh?: { name: string; look: Look };
  /** What it asks, where that is not "Say what you want done." */
  label?: string;
  hint?: string;
  examples?: readonly Example[];
  /** The words only go into the box of its chat, where the answer will come too; the person sends them there. */
  drafts?: boolean;
  /** It is the chat's own box: New Chat puts the cursor here. */
  focuses?: boolean;
  /** Somebody pressed for it: the cursor stands in it. */
  opened?: boolean;
}) {
  const client = useQueryClient();
  const openChat = useOpenChat();
  const navigate = useNavigate();
  const { search } = useLocation();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<"messageBox.failed" | "messageBox.notBegun" | null>(null);
  const sending = useRef(false);
  const field = useId();
  const input = useRef<HTMLTextAreaElement>(null);
  const tooLong = usePasteLimit(COMPOSER_LENGTH, text);
  useComposerFocus(input, focuses);
  useEffect(() => {
    if (opened) input.current?.focus();
  }, [opened]);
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

  /** One thing at a time, for this Heinzel or a new one, and in words when it did not go through. */
  const run = async (otherwise: typeof failed, act: (sessionId: string) => void | Promise<void>) => {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    setFailed(null);
    try {
      await act(to?.session_id ?? (await makeFirstHeinzel(client, fresh.name, fresh.look)));
      if (!to) void client.invalidateQueries({ queryKey: keys.heinzel.sessions });
    } catch {
      setFailed(otherwise);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };
  const send = () => {
    const message = text.trim();
    if (!message) return;
    void run("messageBox.failed", (sessionId) => {
      // The new one's request stays open until its chat has the words, so sending again never makes a second.
      const kept = drafts
        ? prefillDurableDraft(sessionId, message)
        : queueDurableSend(sessionId, message, "typed") !== "failed";
      if (!kept) throw new Error("The message could not be kept.");
      settleFirstHeinzel();
      rememberHeinzel(sessionId);
      setText("");
      openChat(sessionId);
    });
  };
  const begin = (example: Example) =>
    void run("messageBox.notBegun", async (sessionId) => {
      const begun = await beginWith(client, sessionId, example);
      settleFirstHeinzel();
      rememberHeinzel(sessionId);
      // On its own page nothing else changes: the chat beside it stays open.
      navigate({ pathname: `/heinzel/${sessionId}`, search: to ? search : "" }, { replace: !!to, state: { begun } });
    });

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      {!to && (
        <div className="flex items-end gap-3">
          <Figure look={fresh.look} className="w-16" />
          <div className="min-w-0 pb-1">
            <p className="text-xl font-semibold">{fresh.name}</p>
            <p className="text-sm text-foreground/80 sm:text-base">{t("messageBox.who")}</p>
          </div>
        </div>
      )}
      <label htmlFor={field} className={cn("font-semibold", to && !label ? "text-xl" : "text-base")}>
        {label ?? t(to ? "messageBox.label" : "page.say", { name: fresh.name })}
      </label>
      <div className="flex items-end gap-2">
        <StableTextarea
          id={field}
          ref={input}
          value={text}
          maxLength={COMPOSER_LENGTH}
          rows={label ? 1 : 2}
          grows
          readOnly={busy}
          placeholder={hint ?? t("page.say.hint")}
          onValue={type}
          onPaste={tooLong.refused}
          onKeyDown={(event) => {
            // Enter sends, as in every chat of the app; Shift+Enter starts a new line.
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            send();
          }}
          className="min-h-11 min-w-0 flex-1 resize-none rounded-lg border border-border bg-input px-3 py-2.5 text-base"
        />
        <Button
          type="submit"
          variant="solid"
          disabled={busy || !text.trim()}
          aria-label={to && !label ? t("messageBox.sendTo", { name: to.name }) : undefined}
          className="h-11 shrink-0"
        >
          {drafts ? <MessageCircle aria-hidden /> : <SendHorizontal aria-hidden />}
          {t(drafts ? "page.say.toChat" : "messageBox.send")}
        </Button>
      </div>
      {tooLong.line}
      {!to && <FirstWrongAi />}
      {failed && (
        <p role="alert" className="text-sm">
          {t(failed)}
        </p>
      )}
      {examples.length > 0 && (
        <div className="flex flex-col items-start gap-2">
          <p id={`${field}-examples`} className="text-sm text-foreground/80 sm:text-base">
            {t("messageBox.examples", { name: to?.name ?? fresh.name })}
          </p>
          <ul aria-labelledby={`${field}-examples`} className="flex flex-wrap gap-2">
            {examples.map((one) => (
              <li key={one.says}>
                <Button
                  type="button"
                  disabled={busy}
                  className="h-auto min-h-11 rounded-2xl px-3 py-2 text-left font-normal whitespace-normal"
                  onClick={() => begin(one)}
                >
                  {one.says}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </form>
  );
}
