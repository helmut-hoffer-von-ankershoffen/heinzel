import { Square } from "lucide-react";
import type { DurableChat } from "@/chat/DurableSession";
import { COMPOSER_LENGTH } from "@/chat/durableDraft";
import { WrongAiLine } from "@/chat/WrongAiLine";
import { StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { typed } from "@/sound/store";

/** The foot of a chat: the field and its button, or the line of a retired Heinzel. */
export function SessionField({ chat }: { chat: DurableChat }) {
  const {
    agentPending,
    aiSettings,
    answering,
    busy,
    composerForm,
    composerId,
    composerInput,
    draft,
    error,
    fieldDisabled,
    foreignHead,
    headShown,
    headWaits,
    heinzelName,
    navigate,
    ownCutOff,
    params,
    pending,
    query,
    recoveryBlocked,
    resolveRecovery,
    sendBlocked,
    sendDraft,
    sending,
    sessionId,
    setError,
    stop,
    stopFailed,
    stopping,
    storageError,
    updateComposer,
    waitingLine,
    wrongAi,
  } = chat;
  return (
    <div className="flex max-h-[60%] shrink-0 flex-col border-t border-border">
      {foreignHead && !headShown && headWaits && (
        // Its bubble is on another page of the conversation, so it is named here, where the person would write on.
        <section aria-label={t("oneChat.earlier")} className="min-h-0 space-y-1 overflow-y-auto p-3 text-sm">
          <p className="line-clamp-2 break-words">{foreignHead.text}</p>
          {waitingLine("head", false)}
        </section>
      )}
      {query.data?.state === "retired" ? (
        // A retired Heinzel takes no message: one line says so, and its page is where it comes back.
        <div className="flex flex-wrap items-center gap-2 p-3 text-sm">
          <p role="status" className="flex-1">
            {t("durable.retired")}
          </p>
          <Button
            type="button"
            variant="outline"
            className="min-h-11"
            onClick={() => navigate({ pathname: `/heinzel/${sessionId}`, search: params.toString() })}
          >
            {t("durable.retiredPage", { name: heinzelName })}
          </Button>
        </div>
      ) : (
        <form
          ref={composerForm}
          className="chat-panel-composer min-h-0 space-y-2 overflow-y-auto p-3"
          onSubmit={(event) => {
            event.preventDefault();
            sendDraft();
          }}
        >
          {wrongAi && <WrongAiLine wrong={wrongAi} settings={aiSettings} page={`/heinzel/${sessionId}`} />}
          {recoveryBlocked ? (
            <div className="space-y-2 text-sm" role="alert">
              <p>{t("durable.draftUnreadable")}</p>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  if (resolveRecovery()) setError(false);
                }}
              >
                {t("durable.clearUnreadableDraft")}
              </Button>
            </div>
          ) : storageError ? (
            <p className="text-sm" role="alert">
              {t("durable.preservationFailed")}
            </p>
          ) : null}
          {error && !pending && (
            <p role="alert" className="text-sm">
              {t("durable.failed")}
            </p>
          )}
          <div className="flex items-end gap-2">
            <label htmlFor={composerId} className="sr-only">
              {t("oneChat.message", { name: heinzelName })}
            </label>
            <StableTextarea
              id={composerId}
              ref={composerInput}
              rows={2}
              grows
              className="min-h-9 min-w-0 flex-1 resize-none rounded-lg border border-border bg-input px-2 py-1 text-sm"
              // A message on its way, or one that did not go through, stands in the conversation and not here as well.
              value={draft}
              // Two texts put together may be longer than one that is typed; they can still be edited.
              maxLength={Math.max(COMPOSER_LENGTH, draft.length)}
              placeholder={t("durable.placeholder", { name: heinzelName })}
              disabled={fieldDisabled}
              onValue={(typedText) => {
                updateComposer({ text: typedText });
                typed(); // a soundscape plays softer while you type (ADR 0058)
              }}
              onKeyDown={(event) => {
                // Enter sends, as in every chat of the app; Shift+Enter starts a new line.
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  if (draft.trim()) sendDraft();
                }
              }}
            />
            {answering ? (
              <Button
                type="button"
                className="min-w-22 disabled:opacity-100"
                // It stays readable while the line above says that it stops.
                disabled={stopping}
                // The second click of a double-click on Send lands here, and means nothing.
                onClick={(event) => {
                  if (event.detail < 2) stop();
                }}
              >
                <Square aria-hidden="true" className="size-3 fill-current" />
                {t("chat.stop")}
              </Button>
            ) : (
              <Button
                type="submit"
                className="min-w-22"
                disabled={
                  sendBlocked ||
                  // A message that did not go through is retried under its bubble.
                  (pending !== null && !ownCutOff) ||
                  (!agentPending && !draft.trim())
                }
              >
                {busy && !sending
                  ? t("durable.scheduleWorking")
                  : agentPending
                    ? t("durable.retry")
                    : t("durable.send")}
              </Button>
            )}
          </div>
          {stopFailed && (
            <p role="alert" className="text-sm">
              {t("chat.stopFailed")}
            </p>
          )}
        </form>
      )}
    </div>
  );
}
