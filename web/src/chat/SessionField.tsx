import { ChatField } from "@/chat/add/ChatField";
import type { DurableChat } from "@/chat/DurableSession";
import { COMPOSER_LENGTH } from "@/chat/durableDraft";
import { RoomSign } from "@/chat/inside/RoomSign";
import { ModelButton } from "@/chat/model/ModelButton";
import { WrongAiLine } from "@/chat/WrongAiLine";
import { Button } from "@/components/ui/button";
import { AtWork } from "@/crew/AtWork";
import { TodoLine } from "@/crew/TodoLine";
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
    goesNext,
    headShown,
    headWaits,
    heinzelName,
    held,
    joinsIn,
    meanwhile,
    model,
    navigate,
    newestKey,
    ownCutOff,
    params,
    pending,
    query,
    recoveryBlocked,
    resolveRecovery,
    room,
    sendBlocked,
    sendDraft,
    sending,
    sessionId,
    signs,
    setError,
    setHeld,
    stop,
    stopFailed,
    stoppable,
    stopping,
    storageError,
    things,
    updateComposer,
    waitingLine,
    wrongAi,
  } = chat;
  return (
    <div data-chat-foot="" className="flex max-h-[60%] shrink-0 flex-col border-t border-border">
      <TodoLine sessionId={sessionId} name={heinzelName} newest={newestKey} answering={!!answering} />
      <AtWork
        sessionId={sessionId}
        name={heinzelName}
        newest={newestKey}
        answering={!!answering}
        field={composerInput}
      />
      {foreignHead && !headShown && headWaits && (
        // Its bubble is on another page of the conversation, so it is named here, where the person would write on.
        <section aria-label={t("oneChat.earlier")} className="min-h-0 shrink-[999] overflow-y-auto text-sm">
          <div className="space-y-1 p-3">
            <p className="line-clamp-2 break-words">{foreignHead.text}</p>
            {waitingLine("head", false)}
          </div>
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
          className="chat-panel-composer flex min-h-0 flex-col overflow-y-auto p-3"
          onSubmit={(event) => {
            event.preventDefault();
            sendDraft();
          }}
        >
          {/* It may come while somebody writes, with the keyboard open: where both don't fit, this gets shorter and
              scrolls, never the field below it. The space to the field is in it and goes with it. The margin leaves its
              buttons' focus rings whole. */}
          <div className="-mx-1 -mt-1 min-h-0 shrink-[999] space-y-2 overflow-y-auto px-1 pt-1 after:block after:h-2 empty:hidden">
            {wrongAi && (
              <WrongAiLine
                wrong={wrongAi}
                settings={aiSettings}
                page={`/heinzel/${sessionId}`}
                name={heinzelName}
                sessionId={sessionId}
              />
            )}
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
          </div>
          <ChatField
            sessionId={sessionId}
            name={heinzelName}
            things={things}
            input={composerInput}
            id={composerId}
            label={t("oneChat.message", { name: heinzelName })}
            // A message on its way, or one that did not go through, stands in the conversation and not here as well.
            value={draft}
            signs={signs}
            onSigns={(chosen, all) => updateComposer({ text: chosen, signs: all })}
            // Two texts put together may be longer than one that is typed; they can still be edited.
            maxLength={Math.max(COMPOSER_LENGTH, draft.length)}
            placeholder={t("durable.placeholder", { name: heinzelName })}
            disabled={fieldDisabled}
            onValue={(typedText) => {
              updateComposer({ text: typedText });
              setHeld(false); // what is still being written does not go out by itself
              typed(); // a soundscape plays softer while you type (ADR 0058)
            }}
            onKeyDown={(event) => {
              // Enter sends, as in every chat of the app; Shift+Enter starts a new line.
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                if (things.ready && (draft.trim() || things.any)) sendDraft();
              }
            }}
            sign={
              <>
                {room.shown && room.room && (
                  <RoomSign
                    name={heinzelName}
                    room={room.room}
                    open={room.open}
                    button={room.button}
                    onPress={room.toggle}
                  />
                )}
                {model.offers && <ModelButton of={model} name={heinzelName} />}
              </>
            }
            stop={stoppable && !stopping ? stop : null}
            send={{
              label:
                busy && !sending ? t("durable.scheduleWorking") : agentPending ? t("durable.retry") : t("durable.send"),
              look: busy && !sending ? "busy" : agentPending ? "again" : "send",
              beside: joinsIn || goesNext,
              disabled: joinsIn
                ? false
                : sendBlocked ||
                  // A message that did not go through is retried under its bubble. One sent while the answer before it is
                  // being stopped goes out by itself.
                  (pending !== null && !ownCutOff && !stopping) ||
                  held ||
                  !things.ready ||
                  (!agentPending && !draft.trim() && !things.any),
            }}
          />
          {meanwhile.failed && (
            <p role="alert" className="mt-2 text-sm">
              {t("durable.failed")}
            </p>
          )}
          {stopFailed && (
            <p role="alert" className="mt-2 text-sm">
              {t("chat.stopFailed")}
            </p>
          )}
        </form>
      )}
    </div>
  );
}
