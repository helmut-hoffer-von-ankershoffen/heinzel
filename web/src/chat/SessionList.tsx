import type { ReactNode } from "react";
import { Fragment, useState } from "react";
import { keys } from "@/api/keys";
import { ChatSearch } from "@/chat/ChatSearch";
import type { DurableChat } from "@/chat/DurableSession";
import { LeftMessage } from "@/chat/LeftMessage";
import { MessageState } from "@/chat/MessageState";
import { DayHeading, MessageTime, TIME_ROOM } from "@/chat/MessageTime";
import { PageButton, ReadingPlace } from "@/chat/ReadingPlace";
import { CONVERSATION } from "@/chat/showInChat";
import { ToolEvents } from "@/chat/ToolEvents";
import { inputComparison } from "@/chat/ToolLog";
import { TurnEnding } from "@/chat/TurnEnding";
import { UncertainTurnRecovery } from "@/chat/UncertainTurnRecovery";
import { StepsTaken, WorkingLine } from "@/chat/WorkingLine";
import { NotFresh } from "@/components/common";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Prose } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { RunLine } from "@/heinzel/jobs/RunLine";
import { TurnChanges } from "@/heinzel/jobs/UndoChange";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { AnsweredInChat } from "@/notifications/ChatChannelSettings";
import { CostLine } from "./CostLine";
import { SharedMessage, sharedItem } from "./SharedMessage";

/** What a row says: a tool event by a fixed line, a reply as prose, anything else as it was written. */
function MessageText({
  role,
  text,
  id,
  origin,
  report = false,
  cut = false,
}: {
  role: string;
  text: string;
  id?: string;
  origin?: string | null;
  /** A run of a job wrote it, with nobody there: it is read like the card on Today. */
  report?: boolean;
  /** Something ended it early, so its last words may be half of what was meant. */
  cut?: boolean;
}) {
  const shared = role === "user" ? sharedItem({ id, origin, text }) : null;
  if (shared) return <SharedMessage item={shared} />;
  if (role === "tool") return <p>{t("durable.toolEvent")}</p>;
  if (role === "assistant")
    return (
      <Prose small={report} state={cut ? "cut" : "whole"}>
        {text}
      </Prose>
    );
  return <p className="whitespace-pre-wrap">{text}</p>;
}

/** The person's words before the record shows them, at the very place and size they keep then. */
function OnWayBubble({ id, text, at, zone }: { id?: string; text: string; at?: string; zone: string | undefined }) {
  const words = { role: "user", id, text };
  const bubble = (
    <div className="min-w-0 break-words rounded-lg bg-accent px-3 py-2 text-accent-foreground">
      <p className="sr-only">{t("chat.you")}</p>
      <MessageText {...words} />
    </div>
  );
  if (!at) return <div className={TIME_ROOM}>{bubble}</div>;
  return (
    <MessageTime at={at} own tabbable={false} zone={zone}>
      {bubble}
    </MessageTime>
  );
}

/** The person's own messages stand on the right, each bubble as wide as its words, whatever the line under it says. */
const OWN_COLUMN = "ml-auto flex max-w-[85%] flex-col items-end [&>*]:max-w-full";

type Speaker = "tool" | "daemon" | "heinzel" | "you" | "system";

/** Who a conversation row is from: a tool, the daemon, the Heinzel, the person, or the system. */
function speakerOf(message: { role: string; origin?: string | null }): Speaker {
  if (message.role === "tool") return "tool";
  if (message.origin === "daemon") return "daemon";
  if (message.role === "assistant") return "heinzel";
  return message.role === "user" ? "you" : "system";
}

/**
 * Whether the list already has the answer of this turn, so that it never stands there twice. Only that one counts: the
 * report of a job, or the answer to an earlier message, can come behind the question while its own is still written.
 */
const replied = (messages: { role: string; turn_id?: string | null }[] | undefined, turn: string | null): boolean =>
  turn !== null && Boolean(messages?.some((message) => message.role === "assistant" && message.turn_id === turn));

/** The words above a row: the Heinzel by its name, the others by what they are. */
function speakerLabel(speaker: Speaker, heinzelName: string, role: string): string {
  if (speaker === "tool") return t("durable.speaker.tool");
  if (speaker === "daemon") return t("durable.speaker.daemon");
  if (speaker === "heinzel") return heinzelName;
  return speaker === "you" ? t("chat.you") : role;
}

function DaemonTurnInspection({
  sessionId,
  requestId,
  onResolved,
}: {
  sessionId: string;
  requestId: string;
  onResolved: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <Button type="button" size="sm" variant="outline" onClick={() => setOpen(!open)}>
        {open ? "Hide turn state" : "Inspect background turn"}
      </Button>
      {open && (
        <UncertainTurnRecovery sessionId={sessionId} requestId={requestId} allowPendingDaemon onResolved={onResolved} />
      )}
    </div>
  );
}

/** The conversation: its messages, the person's words on their way, and the answer as it is written. */
export function SessionList({ chat, children }: { chat: DurableChat; children: ReactNode }) {
  const {
    activity,
    aiSettings,
    anew,
    busy,
    client,
    closeSearch,
    composerDisabled,
    dayStartAt,
    foreignHead,
    handedOver,
    headWaits,
    heinzelName,
    inputSnapshots,
    jumpTo,
    lastMessage,
    lastReply,
    left,
    list,
    live,
    look,
    newest,
    newestTimed,
    onWay,
    onWayBegins,
    pages,
    partial,
    pending,
    query,
    reading,
    searchOpen,
    searchTarget,
    send,
    sendBlocked,
    sending,
    sessionId,
    showEnd,
    stopping,
    waitingLine,
    working,
    wrongAi,
    zone,
  } = chat;
  return (
    <>
      <ReadingPlace pages={pages} onNewest={showEnd} />
      <div ref={list} {...{ [CONVERSATION]: "" }} className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        {query.isPending && !handedOver && <p role="status">{t("state.loading")}</p>}
        {query.isError &&
          (reading.since === null ? (
            <p role="alert">{t("durable.unavailable")}</p>
          ) : (
            <NotFresh since={reading.since} />
          ))}
        {searchOpen && query.data?.session_id === sessionId && (
          <ChatSearch key={`search:${sessionId}`} sessionId={sessionId} onClose={closeSearch} onJump={jumpTo} />
        )}
        {pages.hasOlder && (
          <PageButton onPress={pages.older} reading={pages.busy && pages.way === "earlier"}>
            {t("durable.older")}
          </PageButton>
        )}
        {query.data && !pages.messages.length && !busy && !onWay && (
          <div className="flex flex-col items-center gap-2 py-6 text-center text-sm text-muted-foreground">
            <HeinzelAvatar {...look} className="h-24 w-16" />
            <p>{t("durable.empty", { name: heinzelName })}</p>
          </div>
        )}
        {pages.messages.map((message, index) => {
          const turnItems =
            message.role === "assistant" && message.turn_id
              ? (activity.data?.items ?? []).filter((item) => item.turn_id === message.turn_id)
              : [];
          const reads =
            message.role === "assistant" && message.turn_id
              ? (inputSnapshots.data?.items ?? []).filter((item) => item.turn_id === message.turn_id)
              : [];
          // The exact record of an answer's tools: under the plain steps, or alone for one from before there were steps.
          const record = (turnItems.length > 0 || reads.length > 0) && (
            <>
              {turnItems.length > 0 && <ToolEvents items={turnItems} label="Tool activity for this reply" />}
              {reads.map((item) => (
                <p key={item.seq} className="text-xs text-muted-foreground">
                  Approved read: {inputComparison(item.status)}.
                </p>
              ))}
            </>
          );
          const found = message.seq === pages.target;
          // Who speaks decides the side and the label: the person on the right, everyone else on the left.
          const speaker = speakerOf(message);
          const own = speaker === "you";
          // While the next message is being answered, the one it went past is left already.
          const passed = sending && message.id === foreignHead?.id;
          const isHead = message.id === foreignHead?.id && !passed;
          const isLeft = (left.has(message.id) || passed) && message.id !== pending?.request_id;
          // Tried again: the same words follow, so the attempt that was set aside is not shown as a second message.
          const follows = pages.messages.slice(index + 1).find((next) => next.role === "user");
          if (isLeft && own && !found && follows?.text === message.text) return null;
          // A run of a job is one quiet line; its report is the answer below it.
          const run = message.role === "user" ? message.job_run : null;
          if (run)
            return (
              <Fragment key={`${message.seq}-${message.id}`}>
                {message.at && dayStartAt.has(index) && <DayHeading at={message.at} zone={zone} />}
                <RunLine
                  sessionId={sessionId}
                  run={run}
                  at={message.at}
                  seq={message.seq}
                  target={found ? searchTarget : undefined}
                  answered={pages.messages[index + 1]?.role === "assistant"}
                >
                  {isHead ? waitingLine("head", false) : null}
                </RunLine>
              </Fragment>
            );
          const bubble = (
            <div
              className={cn(
                "min-w-0 break-words rounded-lg px-3 py-2",
                own ? "bg-accent text-accent-foreground" : "border border-border",
              )}
            >
              <p className={cn("text-xs font-medium", own && "sr-only")}>
                {speakerLabel(speaker, heinzelName, message.role)}
              </p>
              <MessageText
                role={message.role}
                text={message.text}
                id={message.id}
                origin={message.origin}
                report={Boolean(message.job_run)}
                cut={Boolean(message.ending)}
              />
              {message.ending ? (
                <TurnEnding
                  ending={message.ending}
                  limit={message.limit}
                  onGoOn={
                    message.id === lastMessage?.id && !composerDisabled && !wrongAi?.limit
                      ? () => void send(anew(t("chat.goOn")))
                      : undefined
                  }
                />
              ) : null}
              {message.status &&
                message.status !== "completed" &&
                !message.ending &&
                !isLeft &&
                !(isHead && headWaits) &&
                !(own && (message.status === "pending" || message.id === pending?.request_id)) && (
                  <p className="text-xs text-muted-foreground">{t(`durable.status.${message.status}`)}</p>
                )}
              <CostLine message={message} />
            </div>
          );
          const row = (
            <div
              key={`${message.seq}-${message.id}`}
              id={`message-${message.seq}`}
              ref={found ? searchTarget : undefined}
              tabIndex={found ? -1 : undefined}
              data-message-speaker={speaker}
              className={cn(
                "flex min-w-0 gap-2 text-sm",
                found && "rounded border-2 border-primary p-2 outline-none ring-2 ring-primary/30",
              )}
            >
              {speaker === "heinzel" && (
                <HeinzelAvatar view="bust" {...look} className="mt-1 size-6 shrink-0 overflow-hidden" />
              )}
              {/* The person's own row sits on the right: its bubble takes the free space on its left. */}
              <div className={cn("min-w-0 space-y-1", own ? OWN_COLUMN : "flex-1")}>
                {found && <span className="block text-xs font-medium">{t("chatSearch.opened")}</span>}
                {message.at ? (
                  <MessageTime at={message.at} own={own} tabbable={index === newestTimed} zone={zone}>
                    {bubble}
                  </MessageTime>
                ) : (
                  bubble
                )}
                {own && message.id === pending?.request_id ? (
                  waitingLine("own")
                ) : isHead ? (
                  waitingLine("head", own)
                ) : isLeft ? (
                  <LeftMessage
                    sessionId={sessionId}
                    message={message}
                    own={own}
                    settings={aiSettings}
                    disabled={sendBlocked}
                    sent={pages.messages
                      .slice(index + 1)
                      .some((next) => next.role === "user" && next.text === message.text)}
                    onRetry={() => void send(anew(message.text, message.id))}
                  />
                ) : own &&
                  message.seq > lastReply &&
                  message.status === "pending" &&
                  pages.messages.some(
                    (other) =>
                      other.seq > lastReply &&
                      other.seq < message.seq &&
                      other.role === "user" &&
                      other.status === "pending" &&
                      !left.has(other.id),
                  ) ? (
                  <MessageState kind="queued" />
                ) : null}
                {message.role === "assistant" && message.turn_id && message.steps ? (
                  <StepsTaken
                    sessionId={sessionId}
                    turnId={message.turn_id}
                    steps={message.steps}
                    seconds={message.seconds}
                  >
                    {record}
                  </StepsTaken>
                ) : (
                  record
                )}
                {message.changed && message.turn_id && <TurnChanges sessionId={sessionId} turnId={message.turn_id} />}
                {message.role === "user" && message.origin === "self-chat" && <AnsweredInChat />}
                {message.role === "user" && message.origin === "daemon" && !(isHead && headWaits) && !isLeft && (
                  <DaemonTurnInspection
                    sessionId={sessionId}
                    requestId={message.id}
                    onResolved={() => {
                      void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
                    }}
                  />
                )}
              </div>
            </div>
          );
          if (!message.at || !dayStartAt.has(index)) return row;
          return (
            <Fragment key={`${message.seq}-${message.id}`}>
              <DayHeading at={message.at} zone={zone} />
              {row}
            </Fragment>
          );
        })}
        {pages.hasNewer && (
          <PageButton onPress={pages.newer} reading={pages.busy && pages.way === "later"}>
            {t("durable.newer")}
          </PageButton>
        )}
        {onWay && (
          <>
            {onWay.at && onWayBegins && <DayHeading at={onWay.at} zone={zone} />}
            <div data-message-speaker="you" className="flex min-w-0 gap-2 text-sm">
              <div className={cn("min-w-0 space-y-1", OWN_COLUMN)}>
                <OnWayBubble id={pending?.request_id} text={onWay.message} at={onWay.at} zone={zone} />
                {/* The Heinzel's line says that it is being sent; one that did not go through says so here. */}
                {pending && !sending ? waitingLine("own") : null}
              </div>
            </div>
          </>
        )}
        {(partial !== null || working) && (
          // Shown until the journal's final message is read back, so the reply never blinks out. Not a live region: a screen reader hears the final message once, not every word.
          <div className="flex min-w-0 gap-2 text-sm">
            <HeinzelAvatar view="bust" {...look} state="thinking" className="mt-1 size-6 shrink-0 overflow-hidden" />
            <div className="min-w-0 flex-1">
              {partial !== null && !replied(query.data?.messages, live?.turn ?? null) && (
                <div className={TIME_ROOM}>
                  <div
                    data-message-speaker="heinzel"
                    data-streaming=""
                    aria-busy="true"
                    className="break-words rounded-lg border border-border px-3 py-2"
                  >
                    <p className="text-xs font-medium">{heinzelName}</p>
                    <Prose state="writing">{partial.text}</Prose>
                  </div>
                </div>
              )}
              {working && <WorkingLine sessionId={sessionId} name={heinzelName} work={working} stopping={stopping} />}
            </div>
          </div>
        )}
        <div ref={newest} data-newest="" aria-hidden="true" />
        {children}
      </div>
    </>
  );
}
