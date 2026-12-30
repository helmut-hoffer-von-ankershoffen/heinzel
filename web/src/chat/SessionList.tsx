import type { ReactNode } from "react";
import { Fragment, useState } from "react";
import type { SchemaPointed } from "@/api/client";
import { keys } from "@/api/keys";
import { useDataRights } from "@/api/queries";
import { useThere } from "@/api/there";
import { SentThings } from "@/chat/add/SentThings";
import { sameThings, thingsOf } from "@/chat/add/things";
import type { Thing } from "@/chat/add/types";
import { Answer } from "@/chat/answer/Answer";
import { AnswerFoot } from "@/chat/answer/Foot";
import { OwnRow, RewindQuestion, RewoundLine } from "@/chat/answer/OwnRow";
import { MadeFiles } from "@/chat/at/MadeFiles";
import { SignText } from "@/chat/at/SignText";
import { signsOf } from "@/chat/at/signs";
import { CardsBelow } from "@/chat/CardsBelow";
import { TurnClosedQuestions } from "@/chat/DataQuestions";
import type { DurableChat } from "@/chat/DurableSession";
import { EmptyChat } from "@/chat/EmptyChat";
import { FailureLine } from "@/chat/FailureLine";
import { GrowingAnswer } from "@/chat/growingAnswer";
import { HeldWords } from "@/chat/HeldWords";
import { FACE_BESIDE, FACE_RING, FacePress } from "@/chat/inside/FacePress";
import { SummedLine, summedAt } from "@/chat/inside/SummedLine";
import { LeftMessage } from "@/chat/LeftMessage";
import { MessageState } from "@/chat/MessageState";
import { DayHeading, MessageTime, TIME_ROOM } from "@/chat/MessageTime";
import { possibleConfirmation } from "@/chat/outbox";
import { PageButton, ReadingPlace } from "@/chat/ReadingPlace";
import { inputComparison } from "@/chat/readComparisons";
import { TurnSearched } from "@/chat/SearchQuestion";
import { useSettledRows } from "@/chat/settledRows";
import { CONVERSATION } from "@/chat/showInChat";
import { StepsOf, StepsSoFar } from "@/chat/steps/Steps";
import { ToolEvents } from "@/chat/ToolEvents";
import { nothingBeforeStop, TurnEnding } from "@/chat/TurnEnding";
import { standsIn } from "@/chat/there/readThere";
import { SectionLine } from "@/chat/time/SectionLine";
import { TimeLayer } from "@/chat/time/TimeLayer";
import { useChatTime } from "@/chat/time/useChatTime";
import { UncertainTurnRecovery } from "@/chat/UncertainTurnRecovery";
import { useRewind } from "@/chat/useRewind";
import { WorkingLine } from "@/chat/WorkingLine";
import { NotFresh } from "@/components/common";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Prose } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { useCrew } from "@/crew/useCrew";
import { Noticed } from "@/heinzel/goes-by/Noticed";
import { CardResults } from "@/heinzel/jobs/CardResults";
import { RunLine } from "@/heinzel/jobs/RunLine";
import { TurnChanges } from "@/heinzel/jobs/TurnChanges";
import { TurnHands } from "@/heinzel/jobs/TurnHands";
import { MadeInTurn } from "@/heinzel/made/MadeInTurn";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { AnsweredInChat } from "@/notifications/ChatChannelSettings";
import { SharedMessage, sharedItem } from "./SharedMessage";

/** What a row says: a tool event by a fixed line, a reply as prose, anything else as it was written. */
function MessageText({
  sessionId = "",
  role,
  text,
  id,
  origin,
  report = false,
  cut = false,
  pointed,
}: {
  sessionId?: string;
  role: string;
  text: string;
  id?: string;
  origin?: string | null;
  /** A run of a job wrote it, with nobody there: it is read like the card on Today. */
  report?: boolean;
  /** Something ended it early, so its last words may be half of what was meant. */
  cut?: boolean;
  /** What the person's words point at with an "@". */
  pointed?: SchemaPointed[] | null;
}) {
  const shared = role === "user" ? sharedItem({ id, origin, text }) : null;
  if (shared) return <SharedMessage item={shared} />;
  if (role === "tool") return <p>{t("durable.toolEvent")}</p>;
  if (role === "assistant")
    return report ? (
      <Prose small state={cut ? "cut" : "whole"}>
        {text}
      </Prose>
    ) : (
      <Answer sessionId={sessionId} messageId={id ?? ""} text={text} state={cut ? "cut" : "whole"} />
    );
  const signs = signsOf(text, pointed);
  return (
    <p className="whitespace-pre-wrap">
      {signs.length ? <SignText text={text} signs={signs} className="bg-background ring-background" /> : text}
    </p>
  );
}

/** The person's words before the record shows them, at the very place and size they keep then. */
function OnWayBubble({
  id,
  text,
  at,
  zone,
  sessionId,
  things,
  pointed,
}: {
  id?: string;
  text: string;
  at?: string;
  zone: string | undefined;
  sessionId: string;
  things?: Thing[];
  pointed?: SchemaPointed[];
}) {
  const words = { role: "user", id, text, pointed };
  const bubble = (
    <div className="min-w-0 break-words rounded-lg bg-accent px-3 py-2 text-accent-foreground">
      <p className="sr-only">{t("chat.you")}</p>
      <SentThings sessionId={sessionId} things={things} />
      {(text || !things?.length) && <MessageText {...words} />}
    </div>
  );
  return (
    <MessageTime
      at={at}
      own
      tabbable={false}
      zone={zone}
      foot={(shown) => <OwnRow at={at} zone={zone} shown={shown} text={text} />}
    >
      {bubble}
    </MessageTime>
  );
}

/** An answer has no frame: it is what is read here. Written and whole, it has the same place and size. */
const ANSWER = "pt-0.5";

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
    inside,
    openAt,
    lastMessage,
    lastReply,
    left,
    list,
    live,
    look,
    meanwhile,
    newest,
    newestKey,
    newestTimed,
    onWay,
    onWayBegins,
    outbox,
    pages,
    grew,
    growing,
    pending,
    query,
    reading,
    room: { room },
    searchOpen,
    searchTarget,
    showFound,
    send,
    sendBlocked,
    sending,
    sessionId,
    stopping,
    finishing,
    tryAgain,
    sendHeld,
    heldBlocked,
    waitingLine,
    working,
    wrongAi,
    zone,
    composerInput,
    draft,
    updateComposer,
    cardsBelow,
    answering,
  } = chat;
  // One that lives on another computer is changed there, and only what stands in this chat is read from here (ADR 0243).
  const elsewhere = useThere(sessionId) !== undefined;
  const customize = elsewhere ? undefined : () => inside.go("customize", "who");
  const crew = useCrew(chat);
  const time = useChatTime(chat);
  const keep = useSettledRows();
  // Read here, not in a row: a kept row would go on asking for the message that was newest when it was drawn.
  const closedQuestions = useDataRights(sessionId, newestKey).data?.closed ?? [];
  const rewind = useRewind(chat);
  // The person's newest words, for asking again and for changing them; what they shared is no text of theirs.
  const asked = pages.messages.findLast(
    (message) => speakerOf(message) === "you" && !message.job_run && !sharedItem(message),
  );
  // Ordinary messages held together have one pair of buttons. A confirmation always has its own.
  const outboxHeld = outbox.filter((each) => each.held);
  const individual = outboxHeld.filter(possibleConfirmation);
  const group = [...meanwhile.held, ...outboxHeld.filter((each) => !individual.includes(each))];
  const heldWords = (id: string) => {
    if (stopping || (sending && !outboxHeld.length)) return null;
    const one = individual.find((each) => each.request_id === id);
    if (!one && group.at(-1)?.request_id !== id) {
      // A separate confirmation can sit between two drafts that still share a button.
      const index = group.findIndex((each) => each.request_id === id);
      return index < 0 ? null : (
        <p className="text-right text-xs text-muted-foreground">
          {t("oneChat.heldPart", { part: index + 1, count: group.length })}
        </p>
      );
    }
    return (
      <HeldWords
        count={one ? 1 : group.length}
        disabled={(one && heldBlocked(one)) || (composerDisabled && !answering) || wrongAi !== null}
        taking={meanwhile.taking}
        failed={meanwhile.stuck}
        onSend={() => sendHeld(one)}
        onTakeBack={() => void meanwhile.takeBack(one?.request_id)}
      />
    );
  };
  const summed = summedAt(pages.messages, room?.summed_up_to, left);
  const summedLine = <SummedLine sessionId={sessionId} name={heinzelName} at={room?.summed_up_at ?? null} />;
  return (
    <>
      <ReadingPlace pages={pages} />
      <TimeLayer
        time={time}
        sessionId={sessionId}
        away={!pages.atEnd}
        search={{ open: searchOpen, newest: newestKey, onClose: closeSearch, onFound: showFound, onOther: openAt }}
      >
        {/* `relative`: else each line only a screen reader hears lengthens the page around, and the chat slides up. */}
        <div
          ref={list}
          {...{ [CONVERSATION]: "" }}
          className={cn(
            "relative min-h-0 flex-1 space-y-3 overflow-y-auto p-3",
            // The browser's own bar tells of the loaded part only; with a mouse the rail stands in its place.
            time.walks && "pointer-fine:[scrollbar-color:transparent_transparent]",
          )}
        >
          {query.isPending && !handedOver && <p role="status">{t("state.loading")}</p>}
          {query.isError &&
            (reading.since === null ? (
              <p role="alert">{t("durable.unavailable")}</p>
            ) : (
              <NotFresh since={reading.since} />
            ))}
          {pages.hasOlder && (
            <PageButton onPress={pages.older} reading={pages.busy && pages.way === "earlier"}>
              {t("durable.older")}
            </PageButton>
          )}
          {query.data && !standsIn(query.data) && !pages.messages.length && !busy && !onWay && (
            <EmptyChat
              sessionId={sessionId}
              name={heinzelName}
              look={look}
              waits={wrongAi !== null}
              onFace={customize}
            />
          )}
          {crew.rows((message, index) => {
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
            const closed =
              message.role === "assistant" && message.turn_id
                ? closedQuestions.filter((question) => question.turn_id === message.turn_id)
                : [];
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
            // hz's own short answer to words sent while it worked: the line under those words says it.
            if (message.took_in && !found) return null;
            const joined = own ? meanwhile.stateOf(message, pages.messages) : null;
            if (isLeft && own && !found && follows?.text === message.text && sameThings(follows, message)) return null;
            // A run of a job is one quiet line; its report is the answer below it.
            const run = message.role === "user" ? message.job_run : null;
            if (run)
              return (
                <Fragment key={`${message.seq}-${message.id}`}>
                  {index === summed && summedLine}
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
                  "min-w-0 break-words",
                  own
                    ? "rounded-lg bg-accent px-3 py-2 text-accent-foreground"
                    : speaker === "heinzel"
                      ? ANSWER
                      : "rounded-lg border border-border px-3 py-2",
                )}
              >
                {/* The face beside it says who answers; a screen reader hears the name. */}
                <p className={cn("text-xs font-medium", (own || speaker === "heinzel") && "sr-only")}>
                  {speakerLabel(speaker, heinzelName, message.role)}
                </p>
                <SentThings sessionId={sessionId} things={thingsOf(message)} />
                {message.role !== "user" && <StepsOf sessionId={sessionId} message={message} />}
                {!nothingBeforeStop(message) && (message.text || !thingsOf(message).length) && (
                  <MessageText
                    sessionId={sessionId}
                    role={message.role}
                    text={crew.words(message, index)}
                    id={message.id}
                    origin={message.origin}
                    report={Boolean(message.job_run)}
                    cut={Boolean(message.ending)}
                    pointed={message.pointed}
                  />
                )}
                <MadeFiles sessionId={sessionId} made={message.made} />
                {message.ending ? (
                  <TurnEnding
                    ending={message.ending}
                    limit={message.limit}
                    onGoOn={
                      message.id === lastMessage?.id && !composerDisabled && !wrongAi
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
              </div>
            );
            // The person's own words whose answer broke off: what was said and done by then stands between them and why.
            const broke =
              message.role === "user" && Boolean(message.did?.pieces?.length) && working?.requestId !== message.id;
            // How a message without an answer stands; under one's own it is between the bubble and its row.
            const state = joined ? (
              <>
                <MessageState kind={joined} />
                {heldWords(message.id)}
              </>
            ) : own && message.id === pending?.request_id ? (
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
                onRetry={() => void send(anew(message.text, message.id, thingsOf(message), message.pointed))}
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
            ) : null;
            const asks = rewind.asks?.id === message.id ? rewind.asks : null;
            const said = rewind.said && rewind.said.id === message.id ? rewind.said.text : null;
            const shared = own && sharedItem(message) !== null;
            const changes =
              message.id === asked?.id &&
              message.seq < lastReply &&
              !composerDisabled &&
              // Files, and what an @ points at, would be left behind without a word: such a message is asked again as it is.
              !thingsOf(message).length &&
              !message.pointed?.length;
            const above = <SectionLine time={time} place={message.seq} firstOfDay={dayStartAt.has(index)} />;
            const timed = own ? (
              <MessageTime
                at={message.at}
                own
                tabbable={index === newestTimed}
                zone={zone}
                open={Boolean(asks || said)}
                above={above}
                under={broke ? null : state}
                foot={(shown) => (
                  <OwnRow
                    at={message.at}
                    zone={zone}
                    shown={shown}
                    text={shared ? "" : message.text}
                    onRewind={elsewhere ? undefined : () => rewind.press(message)}
                    onChange={
                      changes
                        ? () => {
                            updateComposer({ text: message.text });
                            requestAnimationFrame(() => composerInput.current?.focus());
                          }
                        : undefined
                    }
                    // What stands in the field already is never written over.
                    changeBlocked={Boolean(draft.trim())}
                  />
                )}
              >
                {bubble}
              </MessageTime>
            ) : message.at ? (
              <MessageTime at={message.at} own={false} tabbable={index === newestTimed} zone={zone} above={above}>
                {bubble}
              </MessageTime>
            ) : (
              bubble
            );
            const row = (
              <div
                key={`${message.seq}-${message.id}`}
                id={`message-${message.seq}`}
                ref={found ? searchTarget : undefined}
                tabIndex={found ? -1 : undefined}
                data-message-speaker={speaker}
                className={cn(
                  "relative flex min-w-0 gap-2 text-sm",
                  found && "rounded border-2 border-primary p-2 outline-none ring-2 ring-primary/30",
                )}
              >
                {speaker === "heinzel" && (
                  // Beside the first line: the time of a message has its place above that.
                  <FacePress name={heinzelName} onPress={customize} className={cn(FACE_BESIDE, message.at && "mt-4")}>
                    <HeinzelAvatar view="bust" {...look} className={cn("size-6 overflow-hidden", FACE_RING)} />
                  </FacePress>
                )}
                {/* The person's own row sits on the right: its bubble takes the free space on its left. */}
                <div className={cn("min-w-0 space-y-1", own ? OWN_COLUMN : "flex-1")}>
                  {found && <span className="block text-xs font-medium">{t("chatSearch.opened")}</span>}
                  {timed}
                  {asks && (
                    <RewindQuestion
                      goes={asks.goes}
                      name={heinzelName}
                      busy={rewind.busy}
                      onYes={() => rewind.yes(message)}
                      onCancel={rewind.cancel}
                    />
                  )}
                  {said && (
                    <p role="alert" className="text-xs text-muted-foreground">
                      {said}
                    </p>
                  )}
                  {!own && !broke && state}
                  {message.role === "assistant" && !nothingBeforeStop(message) && (
                    <AnswerFoot
                      sessionId={sessionId}
                      message={message}
                      record={record}
                      onAgain={
                        asked && message.id === lastMessage?.id && !composerDisabled && !sendBlocked
                          ? () => void send(anew(asked.text, undefined, thingsOf(asked), asked.pointed))
                          : undefined
                      }
                    />
                  )}
                  {message.role === "assistant" && message.turn_id && (
                    <TurnSearched sessionId={sessionId} turnId={message.turn_id} newest={newestKey} />
                  )}
                  {message.noticed && query.data?.state !== "retired" && (
                    <Noticed sessionId={sessionId} noticed={message.noticed} newest={newestKey} />
                  )}
                  <TurnClosedQuestions closed={closed} name={heinzelName} />
                  {message.changed && message.turn_id && (
                    <MadeInTurn
                      sessionId={sessionId}
                      turnId={message.turn_id}
                      newest={message.id === lastMessage?.id}
                    />
                  )}
                  {message.changed && message.turn_id && (
                    <TurnChanges
                      sessionId={sessionId}
                      turnId={message.turn_id}
                      newest={message.id === lastMessage?.id}
                    />
                  )}
                  {message.reached_out && message.turn_id && (
                    <TurnHands sessionId={sessionId} turnId={message.turn_id} />
                  )}
                  {!own && message.turn_id && <CardResults sessionId={sessionId} turnId={message.turn_id} />}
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
            const dated = Boolean(message.at) && dayStartAt.has(index);
            const drawn =
              (message.at && dated) || broke ? (
                <Fragment key={`${message.seq}-${message.id}`}>
                  {message.at && dated && <DayHeading at={message.at} zone={zone} />}
                  {row}
                  {broke && (
                    <>
                      <div data-broke-off="" className="flex min-w-0 gap-2 text-sm">
                        <FacePress name={heinzelName} onPress={customize} className={FACE_BESIDE}>
                          <HeinzelAvatar view="bust" {...look} className={cn("size-6 overflow-hidden", FACE_RING)} />
                        </FacePress>
                        <div className="min-w-0 flex-1">
                          <p className="sr-only">{heinzelName}</p>
                          <StepsOf sessionId={sessionId} message={message} />
                        </div>
                      </div>
                      <div className="flex min-w-0 text-sm">
                        <div className={cn("min-w-0 space-y-1", own ? OWN_COLUMN : "flex-1")}>{state}</div>
                      </div>
                    </>
                  )}
                </Fragment>
              ) : (
                row
              );
            const settled =
              message.seq < lastReply &&
              (own || speaker === "heinzel") &&
              !record &&
              !broke &&
              !found &&
              !joined &&
              !isHead &&
              !isLeft &&
              !asks &&
              !said &&
              message.origin !== "daemon" &&
              ![asked?.id, lastMessage?.id, pending?.request_id].includes(message.id);
            const shown = !settled
              ? drawn
              : keep(
                  message,
                  [
                    sessionId,
                    heinzelName,
                    zone,
                    dated,
                    elsewhere,
                    index === newestTimed,
                    crew.words(message, index),
                    time.walks,
                    time.begins.get(message.seq)?.section.title,
                    time.begins.get(message.seq)?.section.at,
                    closed.map((question) => question.id).join(),
                    ...Object.values(look),
                  ],
                  drawn,
                );
            // Around the kept row, not in it: the line moves on while the row stays as it is.
            if (index !== summed) return shown;
            return (
              <Fragment key={`summed-${message.seq}`}>
                {summedLine}
                {shown}
              </Fragment>
            );
          })}
          {pages.hasNewer && (
            <PageButton onPress={pages.newer} reading={pages.busy && pages.way === "later"}>
              {t("durable.newer")}
            </PageButton>
          )}
          {rewind.last && !elsewhere && !sending && !onWay && !working && (
            <RewoundLine
              messages={rewind.messages}
              busy={rewind.busy}
              failed={rewind.said?.id === rewind.last ? rewind.said.text : undefined}
              onUndo={rewind.undo}
            />
          )}
          {onWay && (
            <>
              {onWay.at && onWayBegins && <DayHeading at={onWay.at} zone={zone} />}
              <div data-message-speaker="you" className="flex min-w-0 gap-2 text-sm">
                <div className={cn("min-w-0 space-y-1", OWN_COLUMN)}>
                  <OnWayBubble
                    id={pending?.request_id}
                    text={onWay.message}
                    at={onWay.at}
                    zone={zone}
                    sessionId={sessionId}
                    things={pending?.things}
                    pointed={pending?.pointed}
                  />
                  {/* The Heinzel's line says that it is being sent; one that did not go through says so here. */}
                  {pending && !sending ? waitingLine("own") : null}
                </div>
              </div>
            </>
          )}
          {crew.end}
          {[...meanwhile.waiting, ...outbox]
            .filter((each) => !pages.messages.some((message) => message.id === each.request_id))
            .map((each) => (
              <div key={each.request_id} data-message-speaker="you" className="flex min-w-0 gap-2 text-sm">
                <div className={cn("min-w-0 space-y-1", OWN_COLUMN)}>
                  <OnWayBubble
                    id={each.request_id}
                    text={each.message}
                    at={each.at}
                    zone={zone}
                    sessionId={sessionId}
                    things={each.things}
                    pointed={each.pointed}
                  />
                  {each.refused ? (
                    <FailureLine
                      sent={false}
                      announce
                      reason={each.reason}
                      blocked={wrongAi !== null}
                      disabled={meanwhile.taking}
                      onRetry={() => tryAgain(each.request_id)}
                      onLeave={() => void meanwhile.takeBack(each.request_id)}
                    />
                  ) : (
                    <MessageState
                      kind={
                        each.unseen
                          ? "unseen"
                          : each.held
                            ? "held"
                            : each.accepted
                              ? "meanwhile"
                              : meanwhile.flying.has(each.request_id)
                                ? "sending"
                                : "queued"
                      }
                    />
                  )}
                  {!each.held && !each.refused && outbox.includes(each) && (
                    <HeldWords
                      taking={meanwhile.taking}
                      failed={false}
                      onTakeBack={() => void meanwhile.takeBack(each.request_id)}
                    />
                  )}
                  {heldWords(each.request_id)}
                </div>
              </div>
            ))}
          <GrowingAnswer growing={growing} onGrown={grew}>
            {(text) =>
              (text !== null || working) && (
                // Shown until the journal's final message is read back, so the reply never blinks out. Not a live region: a screen reader hears the final message once, not every word.
                // Its first line stands where it stays: below the place that the time has once it is whole.
                <div className={cn("group/live flex min-w-0 gap-2 text-sm", TIME_ROOM)}>
                  {/* Beside its words and steps as beside any answer; before there are any, it is seen at work in its line alone. */}
                  <FacePress
                    name={heinzelName}
                    onPress={customize}
                    className={cn(
                      FACE_BESIDE,
                      (text === null || replied(query.data?.messages, live?.turn ?? null)) &&
                        "hidden group-has-[[data-did]]/live:flex",
                    )}
                  >
                    <HeinzelAvatar view="bust" {...look} className={cn("size-6 overflow-hidden", FACE_RING)} />
                  </FacePress>
                  <div className="min-w-0 flex-1">
                    {working && <StepsSoFar sessionId={sessionId} work={working} text={text} onGrown={grew} />}
                    {text !== null && !replied(query.data?.messages, live?.turn ?? null) && (
                      <div
                        data-message-speaker="heinzel"
                        data-streaming=""
                        aria-busy="true"
                        className={cn("min-w-0 break-words", ANSWER)}
                      >
                        <p className="sr-only">{heinzelName}</p>
                        <Answer sessionId={sessionId} messageId="" text={text} state="writing" />
                      </div>
                    )}
                    {working && (
                      <WorkingLine
                        sessionId={sessionId}
                        name={heinzelName}
                        look={look}
                        work={working}
                        newest={newestKey}
                        stopping={stopping}
                        finishing={finishing}
                      />
                    )}
                  </div>
                </div>
              )
            }
          </GrowingAnswer>
          {crew.waiting}
          <div ref={newest} data-newest="" aria-hidden="true" />
          {children}
        </div>
      </TimeLayer>
      <CardsBelow {...cardsBelow} />
    </>
  );
}
