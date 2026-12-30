// A durable personal session has a different id and service from the legacy runner chat.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { flushSync } from "react-dom";
import { useLocation, useNavigate, useSearchParams } from "react-router";
import { chatKey, sendChat } from "@/api/chat";
import {
  ApiError,
  api,
  authorityMiddleware,
  type SchemaChatSession,
  type SchemaPointed,
  type SchemaSessionMessage,
  type SchemaSessionSnapshot,
  type SchemaUserChatAnswer,
} from "@/api/client";
import { useDaemonStatus } from "@/api/daemon";
import { keys } from "@/api/keys";
import { standing } from "@/api/standing";
import { type StreamEvent, stream } from "@/api/stream";
import { useThere } from "@/api/there";
import { authorityEpoch, subscribeAuthority } from "@/api/token";
import { setFirst, thingIds, thingsOf, useThings } from "@/chat/add/things";
import type { Thing } from "@/chat/add/types";
import { NO_SIGNS, pointedIn } from "@/chat/at/signs";
import { type Diagnostics, diagnosticsEvent } from "@/chat/ChatDiagnostics";
import { carry, onScreen } from "@/chat/carry";
import { setConversationBusy } from "@/chat/conversationBusy";
import { rememberHeinzel } from "@/chat/defaultHeinzel";
import {
  anewId,
  besideMessage,
  type DurableComposerState,
  type DurableRequest,
  givenBack,
  queuedDurableSend,
  SEND_REQUESTED,
  takeDurableSend,
  useDurableDraft,
  withoutWords,
} from "@/chat/durableDraft";
import { type Asked, withAsked, withTurn } from "@/chat/endedTurn";
import { FailureLine } from "@/chat/FailureLine";
import { aboutAccess, type Ended, inShort, leaveTurn, reasonOf } from "@/chat/failedTurn";
import { growingAnswer, useGrowing } from "@/chat/growingAnswer";
import { sameSignIn } from "@/chat/handOver";
import { takeCheckIn, useSayKnown } from "@/chat/inside/known";
import { REVIEWS } from "@/chat/inside/parts";
import { useInside } from "@/chat/inside/place";
import { grownTokens, useRoom } from "@/chat/inside/useRoom";
import { flyingNow, type Seen, sentAt, takesOff } from "@/chat/keptMessages";
import { keepLeftReason, leftReason } from "@/chat/leftTurns";
import { MessageState } from "@/chat/MessageState";
import { useMeanwhile } from "@/chat/meanwhile";
import { FromHereOn } from "@/chat/model/ModelWindow";
import { useChatModel } from "@/chat/model/useChatModel";
import {
  anyHeld,
  arrivedAtHz,
  beforeSending,
  firstOf,
  heldBack,
  isPlain,
  mayAsk,
  newestSeen,
  nextStep,
  notBehind,
  onceMore,
  possibleConfirmation,
  type Standing,
  wayOf,
  whatCame,
  without,
} from "@/chat/outbox";
import { useConversationPages } from "@/chat/pages";
import { useReadComparisons } from "@/chat/readComparisons";
import { SessionCards } from "@/chat/SessionCards";
import { SessionField } from "@/chat/SessionField";
import { SessionHead } from "@/chat/SessionHead";
import { SessionList } from "@/chat/SessionList";
import { result, sessionOptions } from "@/chat/sessionQuery";
import { showInChat } from "@/chat/showInChat";
import { useLong, useStopTurn } from "@/chat/stopTurn";
import { isAway, isKept, readChat, standsIn } from "@/chat/there/readThere";
import { useThereNow } from "@/chat/there/ThereFoot";
import { useSearchKey } from "@/chat/time/useSearchKey";
import { useTurnAction, useTurnState } from "@/chat/UncertainTurnRecovery";
import { useCardInView } from "@/chat/useCardInView";
import { type Work, workAfter, workOf } from "@/chat/WorkingLine";
import { heinzelAnswered, heinzelChanged, heinzelIs } from "@/heinzel/changed";
import { useChangesFollow } from "@/heinzel/jobs/changes";
import { useChatFollowsRuns } from "@/heinzel/jobs/queries";
import { appearanceLook } from "@/heinzel/look";
import { useWrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";
import { isDurableSession, useComposerFocus } from "@/lib/chatIntent";
import { dayStarts } from "@/lib/dayTime";
import { cursorToEnd } from "@/lib/growingField";
import { ownZone } from "@/lib/ownZone";
import { showEnd, stayAtEnd } from "@/lib/stayAtEnd";

const DAEMON_TICK_CLOCK_SKEW_MS = 60_000;

const REVIEW_LINKS = [
  "agent-chat",
  "approval-chat",
  "approval-request",
  "agent-open-request",
  "contract-chat",
  "schedule-chat",
  "schedule-request",
  "notification-chat",
  "connected-chat",
];

/** The message an address leads to: by its number, or by the cursor of the page that begins with it (`useOpenChatAt`). */
function conversationJump(state: unknown, sessionId: string): number | string | null {
  if (!state || typeof state !== "object" || !("conversationJump" in state)) return null;
  const jump = state.conversationJump;
  if (!jump || typeof jump !== "object" || !("sessionId" in jump) || jump.sessionId !== sessionId) return null;
  if ("place" in jump && Number.isSafeInteger(jump.place) && Number(jump.place) > 0) return Number(jump.place);
  return "cursor" in jump && typeof jump.cursor === "string" && jump.cursor ? jump.cursor : null;
}

function requirePersonalChat(chat: SchemaChatSession, sessionId: string, chatId?: string): SchemaChatSession {
  if (chat.personal_session_id !== sessionId || (chatId !== undefined && chat.id !== chatId)) {
    throw new Error("This conversation does not belong to the selected Heinzel.");
  }
  return chat;
}

function rejectedBeforeAcceptance(reason: unknown): boolean {
  return (
    reason instanceof ApiError &&
    reason.status === 400 &&
    reason.message === "This personal agent cannot run until its runner isolation and grants are verified"
  );
}

/** The reply so far after one streamed `text` event: its delta appended, or the whole text when it starts over. */
export function grownReply(previous: string, event: StreamEvent): string {
  if (event.event !== "text" || typeof event.data.text !== "string") return previous;
  return event.data.replace === true ? event.data.text : previous + event.data.text;
}

/**
 * Bring the newest message to the bottom of the conversation's own scroll area. Not `scrollIntoView`: on a phone that
 * also scrolls the page under the pane, which pushes the composer below the screen.
 */
function revealNewest(box: HTMLElement | null, marker: HTMLElement | null) {
  if (box && marker) showEnd(box, marker);
}

/** The review links whose panels live on the Heinzel's page (`/heinzel/:id`), not in the chat. */

/** One Heinzel's chat (ADR 0157): every chat is with a Heinzel, and Close collapses the panel. */
/** How long after a message was accepted the chat keeps polling for a reply written elsewhere. */
export const ANSWERING_WINDOW_MS = 5 * 60_000;

/** How long a message sent elsewhere may take until its answer starts, before it counts as not answered. */
const START_MS = 20_000;
const justSent = (head: { at: string }, now = Date.now()) => now - Date.parse(head.at) < START_MS;

/** The head as it waits: its turn comes when the answer before it ends, which may take many minutes. */
function waitingSince<Head extends { at: string }>(
  head: Head | null,
  messages: { role: string; at?: string | null }[] | undefined,
): Head | null {
  const before = messages?.findLast((message) => message.role === "assistant" && message.at)?.at;
  return head && before && Date.parse(before) > Date.parse(head.at) ? { ...head, at: before } : head;
}

type TurnNow = {
  request_id?: string;
  status: string;
  running?: boolean;
  goes_on?: number | null;
  waits_for?: string | null;
};
/** How often this window asks for an answer that goes on, before it says that it failed. */
const TRIES = 3;

/**
 * The name of the time an answer goes on by itself after hz was cut off in it (ADR 0157); null when it does not, or when
 * this window has `tried` that time often enough.
 */
function goesOnAs(turn: TurnNow | null | undefined, tried: string | null): string | null {
  const name = turn?.goes_on ? `${turn.request_id}-${turn.goes_on}` : null;
  return name === tried ? null : name;
}

/** What the line under an unanswered message says: nothing yet, that it is being answered, or that it failed. */
function waitsFor(
  turn: { data?: TurnNow; isPending: boolean },
  failedHere: boolean,
  tried: string | null,
  justSent = false,
): "answering" | "failed" | null {
  const { data } = turn;
  if (!data) return turn.isPending && !failedHere ? null : "failed";
  if (data.status === "completed") return null;
  if (data.waits_for || goesOnAs(data, tried)) return "answering";
  if ((data.status === "unresolved" && data.running) || (data.status === "pending" && justSent)) return "answering";
  return "failed";
}

/** Whether hz was cut off in this turn: it began, there is no answer, and nobody works on it any more. */
const cutOff = (turn: { data?: TurnNow }, tried: string | null): boolean =>
  turn.data?.status === "unresolved" && !turn.data.running && !goesOnAs(turn.data, tried);

/** A message whose answer this window waits for: `gone` lets its request go, `over` once the answer has its end. */
type OnItsWay = { asked: Asked; gone: AbortController; over: boolean };

/** The poll interval while a queue head this tab did not send is recent enough to still be answering. */
export function answeringElsewhere(
  head: { id: string; at: string } | null | undefined,
  ownRequest: string | undefined,
  now = Date.now(),
): number | false {
  if (!head || head.id === ownRequest) return false;
  const at = Date.parse(head.at);
  return Number.isFinite(at) && now - at < ANSWERING_WINDOW_MS ? 2000 : false;
}

export function DurableSession({ sessionId, onClose }: { sessionId: string; onClose: () => void }) {
  const authority = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  return <DurableSessionView key={authority} authority={authority} sessionId={sessionId} onClose={onClose} />;
}

const NO_MESSAGES: SchemaSessionMessage[] = [];
const NO_REQUESTS: DurableRequest[] = [];

/** How often a chat is read whose Heinzel lives on another computer: that one can't say by itself that it has news. */
const THERE_MS = 5_000;
/** The way to the other computer broke off while it answered: it works on, and its record says how that ends. */
const cutOnTheWay = (reason: unknown) => isAway(reason) || (reason instanceof ApiError && reason.status === 502);

/** What a chat knows and does; its four parts, each in a file of its own, draw it. */
function useDurableChat({
  authority,
  sessionId,
  onClose,
}: {
  authority: number;
  sessionId: string;
  onClose: () => void;
}) {
  const client = useQueryClient();
  /** Set when its Heinzel lives on another computer (ADR 0243). */
  const there = useThere(sessionId);
  const shareDecision = useRef<AbortController | null>(null);
  useEffect(() => () => shareDecision.current?.abort(), []);
  const [params, setParams] = useSearchParams();
  const { state: routeState } = useLocation();
  // 0 while the search is closed; another number each time it is asked for.
  const [searchOpen, setSearchOpen] = useState(0);
  const searchFrom = useRef<HTMLElement | null>(null);
  const openSearch = useCallback((from?: Element | null) => {
    searchFrom.current = from instanceof HTMLElement ? from : null;
    setSearchOpen((count) => count + 1);
  }, []);
  const inside = useInside(sessionId);
  const [diagnostics, setDiagnostics] = useState<{ id: string; snapshot: Diagnostics }[]>([]);
  const pendingSearchJump = conversationJump(routeState, sessionId);
  const {
    state: composer,
    update: updateComposer,
    now: keptNow,
    storageError,
    recoveryBlocked,
    resolveRecovery,
    setLocked: lockDraft,
    added,
  } = useDurableDraft(sessionId, authority);
  const { text, pending, agentPending, checkInRequest, outbox = NO_REQUESTS } = composer;
  // Photos, files and folders for the next message.
  const things = useThings(sessionId);
  const [error, setError] = useState(false);
  // A failed message is being tried again or left, and what came of that if it did not work.
  const [settling, setSettling] = useState(false);
  const [notice, setNotice] = useState<{ id: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  // The reply a turn is writing, shown while it streams; the journal's final message replaces it (ADR 0122).
  const [growing] = useState(growingAnswer);
  // What the answer this window waits for is at, from its stream.
  const [live, setLive] = useState<Work | null>(null);
  const onItsWay = useRef<OnItsWay | null>(null);
  const [scheduleBusy, setScheduleBusy] = useState(false);
  const [scheduleError, setScheduleError] = useState(false);
  const [scheduleErrorMessage, setScheduleErrorMessage] = useState<string | null>(null);
  const [intentNotice, setIntentNotice] = useState(false);
  // Asked for inside the Heinzel. Once there is a schedule, or something about one is open, its card shows by itself.
  const [checkInOpen, setCheckInOpen] = useState(false);
  const checkIn = useRef<HTMLElement>(null);
  const searchTarget = useRef<HTMLDivElement>(null);
  const newest = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const listEnd = useRef<ReturnType<typeof stayAtEnd> | null>(null);
  const opensAtEnd = useRef(true);
  useEffect(() => {
    if (!list.current || !newest.current || typeof ResizeObserver === "undefined") return;
    listEnd.current = stayAtEnd(list.current, newest.current, () => opensAtEnd.current);
    return () => listEnd.current?.stop();
  }, []);
  // A review link to a panel of the Heinzel's page (terms, recurring turns, notices, sources) lands on that page, with
  // this chat beside it; reviews decided in the chat itself (`agent-chat`, `approval-chat`) stay here. Only the
  // arrival counts: a review link left in the address never pulls the person back from where they went next.
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [arrival] = useState(() => ({
    review: REVIEWS.some((key) => params.has(key)),
    pathname,
    search: params.toString(),
  }));
  useEffect(() => {
    const page = `/heinzel/${sessionId}`;
    if (arrival.review && arrival.pathname !== page)
      navigate({ pathname: page, search: arrival.search }, { replace: true });
  }, [arrival, sessionId, navigate]);
  // Escape or Close in the search field returns focus to the name, whose menu opened it.
  const nameButton = useRef<HTMLButtonElement>(null);
  const focusMore = () => nameButton.current?.focus();
  // Closed, the keyboard goes on at the message that was found, or where it was before the search.
  const closeSearch = (place?: number) => {
    setSearchOpen(0);
    const row = place === undefined ? null : document.getElementById(`message-${place}`);
    const from = searchFrom.current;
    if (row) row.focus({ preventScroll: true });
    else if (from?.isConnected && from !== document.body) from.focus();
    else focusMore();
  };
  // What was said elsewhere is searched where it is kept (ADR 0243).
  useSearchKey(list, there ? null : openSearch);
  // A result opens its message here, or that Heinzel's chat at the message; the review links of this chat are dropped.
  const openAt = (target: string, place: number) => {
    if (!isDurableSession(target)) return;
    setSearchOpen(0);
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const key of REVIEW_LINKS) next.delete(key);
        next.set("chat", target);
        return next;
      },
      { state: { conversationJump: { sessionId: target, place } } },
    );
  };
  const clearScheduleError = () => {
    setScheduleError(false);
    setScheduleErrorMessage(null);
  };
  const visibleScheduleError = (reason: unknown): string | null => {
    const message = reason instanceof Error ? reason.message : "";
    return message.startsWith("Check-ins are blocked because the background service version") ? message : null;
  };
  const controlRequest = useRef<string | null>(params.get("approval-request"));
  const composerInput = useRef<HTMLTextAreaElement>(null);
  const composerForm = useRef<HTMLFormElement>(null);
  const composerId = useId();
  const running = useRef(false);
  /** The answer this window asked for has not begun, for a run of the Heinzel's own comes first. */
  const behindRun = useRef(false);
  const query = useQuery({
    ...sessionOptions(sessionId),
    queryFn: () => readChat(client, sessionId),
    placeholderData: (previous) => previous,
    // A message another surface sent (the Mac menu bar's quick entry) may still be answering: keep the page fresh
    // until its reply lands, so opening the chat mid-turn shows it without a manual check.
    refetchInterval: (current) =>
      answeringElsewhere(current.state.data?.queue_head, pending?.request_id) || (there ? THERE_MS : false),
  });
  const reading = standing(query);
  useChatFollowsRuns(sessionId);
  const pages = useConversationPages(sessionId, query.data, list);
  const { jump: jumpTo, open: openPage } = pages;
  const showFound = useCallback((place: number) => openPage({ place }, true), [openPage]);
  useEffect(() => {
    if (!pendingSearchJump) return;
    if (typeof pendingSearchJump === "string") jumpTo(pendingSearchJump);
    else showFound(pendingSearchJump);
    setParams((current) => current, { replace: true, state: null });
  }, [pendingSearchJump, setParams, showFound, jumpTo]);
  // Each jump scrolls and focuses its message once; a refetch or poll never takes focus back from the composer.
  const { jumped } = pages;
  // Before the page is painted: the older place never stands there unscrolled, with the keyboard nowhere.
  useLayoutEffect(() => {
    if (jumped === undefined) return;
    searchTarget.current?.scrollIntoView?.({ block: "center" });
    // Who goes from place to place in the search keeps the keyboard there.
    if (!document.activeElement?.closest('[role="search"]')) searchTarget.current?.focus({ preventScroll: true });
  }, [jumped]);
  // Days and times on this device's clock, as the Heinzel is told them (ADR 0251); not the calendar's zone.
  const zone = ownZone();
  const days = pages.messages.map((message) => message.at);
  const dayStartAt = dayStarts(days, zone);
  // The one tab stop is the newest message that has a time row; a newest message without a time has none.
  const newestTimed = pages.messages.findLastIndex((message) => Boolean(message.at));
  const room = useRoom(sessionId, query.data?.messages ?? NO_MESSAGES, inside.open, useGrowing(growing, grownTokens));
  const lastMessage = query.data?.messages?.at(-1);
  const newestKey = lastMessage ? `${lastMessage.seq}-${lastMessage.id}-${lastMessage.status}` : "";
  useChangesFollow(sessionId, newestKey);
  // Opening a conversation or getting a new message shows the newest one, unless the person reads at an older place.
  // A turn of this conversation is on its way: the message was handed over and the reply is awaited.
  const sending = busy && pending !== null;
  /** Whether the newest answer was read while it was written. */
  const readAlong = useRef(false);
  useLayoutEffect(() => {
    if (live) listEnd.current?.grown();
  }, [live]);
  const grew = () => {
    readAlong.current = true;
    listEnd.current?.grown();
  };
  useEffect(() => {
    if (!sending) return;
    readAlong.current = false;
    listEnd.current?.release();
  }, [sending]);
  const { atEnd } = pages;
  const readsEnd = useRef(atEnd);
  readsEnd.current = atEnd;
  opensAtEnd.current = atEnd && jumped === undefined;
  const [endAsked, setEndAsked] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `endAsked` is the press on "Newest messages"
  useEffect(() => {
    // Who read down to the newest message from an older place is there already: only something new moves them.
    if ((newestKey || sending) && readsEnd.current) {
      // Who went up while the answer grew, or opened a step of it, stays there when its final message takes its place.
      if (listEnd.current?.reads()) return;
      if (readAlong.current && listEnd.current?.follows() === false) return;
      revealNewest(list.current, newest.current);
      listEnd.current?.shown();
    }
  }, [newestKey, sending, endAsked]);
  const toNewest = () => {
    pages.toEnd();
    listEnd.current?.release();
    setEndAsked((count) => count + 1);
  };
  const { cards, below, open: openCards } = useCardInView(sessionId, list, newest, newestKey, listEnd);
  const activity = useQuery({
    queryKey: ["heinzel", "tool-activity", sessionId],
    queryFn: async () => {
      const page = await result(
        api.GET("/heinzel/tool-activity", { params: { query: { session_id: sessionId, limit: 20 } } }),
      );
      if (page.session_id !== sessionId) throw new Error("Unexpected activity session");
      return page;
    },
    retry: false,
  });
  const inputSnapshots = useReadComparisons(sessionId);
  const daemonStatus = useDaemonStatus(query.data?.schedule?.status === "active");
  const approvalChatId = params.get("approval-chat");
  const agentChatId = params.get("agent-chat");
  const scopedChatKey = (id: string) => [...chatKey(id), "durable", authority, sessionId];
  const authorityCurrent = () => authorityEpoch() === authority;
  const rememberChat = (chat: SchemaChatSession, expectedId?: string) => {
    if (!authorityCurrent()) throw new Error("Browser authority changed");
    requirePersonalChat(chat, sessionId, expectedId);
    client.setQueryData(scopedChatKey(chat.id), chat);
  };
  async function readScopedChat(id: string, signal?: AbortSignal) {
    const chat = await result(
      api.GET("/system/runner/chat/show", {
        params: { query: { session: id } },
        middleware: authorityMiddleware(authority),
        signal,
      }),
    );
    if (!authorityCurrent()) throw new Error("Browser authority changed");
    return requirePersonalChat(chat, sessionId, id);
  }
  const agentChatQuery = useQuery({
    queryKey: scopedChatKey(agentChatId ?? ""),
    queryFn: ({ signal }) => readScopedChat(agentChatId ?? "", signal),
    enabled: agentChatId !== null,
    retry: false,
    gcTime: 0,
  });
  const agentChat =
    authorityCurrent() &&
    agentChatQuery.data?.personal_session_id === sessionId &&
    agentChatQuery.data.id === agentChatId
      ? agentChatQuery.data
      : undefined;
  const agentChatUnavailable = agentChatId !== null && !agentChat;
  // The server's turn state decides, never the kind of error: a turn that started may have done something, so it is set
  // aside before its words are sent anew; one that still runs is waited for; one that finished only has to be read.
  const queued = query.data?.queue_head;
  // This tab's own message after a reload: hz may be about to begin it, or answer it while nobody here listens. One
  // that is known to have failed has a reason, and is not waited for.
  const ownHead = waitingSince(
    !error && !pending?.reason && queued && queued.id === pending?.request_id ? queued : null,
    query.data?.messages,
  );
  /** The time an answer should have gone on by itself, and did not. */
  const [tried, setTried] = useState<string | null>(null);
  const turnState = useTurnState(
    sessionId,
    pending?.request_id ?? "",
    !!pending?.accepted && !busy,
    answeringElsewhere(ownHead, undefined) !== false,
  );
  const left = new Set(pages.left);
  // The earliest message without an answer, when this tab did not send it: another window did, or an earlier visit.
  const elsewhere = queued && queued.id !== pending?.request_id ? queued : null;
  const elsewhereSince = waitingSince(elsewhere, query.data?.messages);
  const headState = useTurnState(
    sessionId,
    elsewhere?.id ?? "",
    elsewhere !== null && !busy,
    answeringElsewhere(elsewhereSince, pending?.request_id) !== false,
  );
  /** What went along with a message stands above the field again. */
  const giveBack = ({ things: along, place_first, place_name }: DurableRequest) => {
    things.giveBack(along);
    if (place_first && !things.first) setFirst(sessionId, { place: place_first, name: place_name ?? place_first });
  };
  const headBegun = headState.data?.status === "unresolved" || headState.data?.status === "completed";
  const meanwhile = useMeanwhile(
    sessionId,
    composer.meanwhile,
    left,
    { update: updateComposer, now: keptNow, authority, giveBack },
    query.data,
    pending?.request_id,
    headBegun ? elsewhere?.id : undefined,
  );
  /** What waits now, for an answer whose end is heard long after it was asked for. */
  const behind = useRef(meanwhile.waiting);
  behind.current = meanwhile.waiting;
  // Words that wait since a Stop hold nothing up: they have a line of their own (`HeldWords`), until another window has
  // them answered.
  const heldHead = meanwhile.held.some((each) => each.request_id === elsewhere?.id);
  const foreignHead = heldHead ? null : elsewhere;
  const foreignWaits = heldHead ? null : elsewhereSince;
  const beginOwn = useTurnAction(sessionId, pending?.request_id ?? "");
  const beginHead = useTurnAction(sessionId, foreignHead?.id ?? "");
  // The record keeps an answered message as it was sent, so what still waits is what came after the newest reply.
  const lastReply = Math.max(
    0,
    ...(query.data?.messages ?? [])
      .filter((message) => message.role === "assistant" && !message.took_in)
      .map((message) => message.seq),
  );
  // The record tells of an answer at once, and how its turn stands is read a little later: from here on it is over, and
  // the next message is one of its own.
  const ownTurn = pending?.accepted && !busy ? turnState.data?.turn_id : undefined;
  const ownRecorded =
    !!ownTurn &&
    !!query.data?.messages?.some(
      (message) => message.role === "assistant" && message.turn_id === ownTurn && !message.took_in,
    );
  // Left and opened again in this page while it is on its way: how it goes on is heard here too.
  const flies = !!pending && !busy && meanwhile.flying.has(pending.request_id);
  const ownWaits =
    !pending || sending || ownRecorded || flies
      ? null
      : pending.accepted
        ? waitsFor(turnState, error, tried, ownHead !== null && justSent(ownHead, turnState.dataUpdatedAt))
        : "failed";
  const headWaits = !foreignWaits || busy ? null : waitsFor(headState, false, tried, justSent(foreignWaits));
  // A message that hz was cut off in holds nothing up: the next one goes past it and leaves it, as "Leave it" does. hz
  // records that when it answers the next one, so the composer is free, and the old message keeps its line.
  const ownCutOff = !busy && !!pending?.accepted && queued?.id === pending.request_id && cutOff(turnState, tried);
  const headCutOff = !busy && foreignHead !== null && cutOff(headState, tried);
  // What runs there may be the Heinzel's own work and no answer to anybody: then one can write, and that is answered next.
  const ownRun =
    foreignHead !== null &&
    headWaits !== "failed" &&
    (foreignHead.origin === "daemon" ||
      !!query.data?.messages?.some((message) => message.id === foreignHead.id && message.job_run));
  const headFirst = foreignHead !== null && !headCutOff && !ownRun;
  // Another window or the phone waits for an answer: one writes and sends here as there, and hz takes it in or answers it
  // next. Only a message that failed has to be settled first.
  const headHolds = headFirst && headWaits === "failed";
  /** How that one stands is still being read: a press on Send waits for it. */
  const headUnread = headFirst && headWaits === null && !busy;
  const composerDisabled =
    busy || (pending !== null && !ownCutOff) || agentPending !== null || !query.data || recoveryBlocked || headHolds;
  // No message can be answered now: none is sent, and the words stay in the field.
  const wrongAi = useWrongAi(sessionId);
  // What was asked in another box of the app stands here before this conversation was read, and is sent once it was.
  const handedOver =
    wrongAi ||
    pending ||
    agentPending ||
    recoveryBlocked ||
    (query.data ? composerDisabled || headFirst : query.isError)
      ? null
      : queuedDurableSend(sessionId, text);
  /** The person's words that the record doesn't show yet. */
  const onWay = pages.messages.some((message) => message.id === pending?.request_id) ? null : (pending ?? handedOver);
  const onWayBegins = Boolean(onWay?.at && dayStarts([...days, onWay.at], zone).has(days.length));
  // One writes the next message while an answer comes, and what was begun is never taken away.
  const draft = handedOver ? "" : besideMessage(composer);
  // They count from the beginning of the kept text; an older version kept a message on its way in front of it.
  const signs = (draft === composer.text && composer.signs) || NO_SIGNS;
  const headShown = !!foreignHead && pages.messages.some((message) => message.id === foreignHead.id);
  const approvalQuery = useQuery({
    queryKey: scopedChatKey(approvalChatId ?? ""),
    queryFn: ({ signal }) => readScopedChat(approvalChatId ?? "", signal),
    enabled: approvalChatId !== null,
    retry: false,
    gcTime: 0,
  });
  const approvalChat =
    authorityCurrent() &&
    approvalQuery.data?.personal_session_id === sessionId &&
    approvalQuery.data.id === approvalChatId
      ? approvalQuery.data
      : undefined;
  const activeDaemon = query.data?.schedule?.status === "active" ? daemonStatus.data : undefined;
  const daemonStatusUpdatedAt = daemonStatus.dataUpdatedAt;
  const daemonTickAgeMs = activeDaemon?.last_tick ? Date.now() - Date.parse(activeDaemon.last_tick) : null;
  const staleDaemonTick =
    daemonStatusUpdatedAt > 0 &&
    activeDaemon?.installed === true &&
    (daemonTickAgeMs === null ||
      !Number.isFinite(daemonTickAgeMs) ||
      daemonTickAgeMs < -DAEMON_TICK_CLOCK_SKEW_MS ||
      (activeDaemon.interval_minutes !== null && daemonTickAgeMs > activeDaemon.interval_minutes * 2 * 60_000));
  const daemonReadinessMessage = activeDaemon
    ? !activeDaemon.installed
      ? t("durable.daemonAbsent")
      : activeDaemon.paused
        ? t("durable.daemonPaused")
        : !activeDaemon.loaded ||
            !activeDaemon.version ||
            !activeDaemon.installed_version ||
            activeDaemon.version_mismatch
          ? t("durable.daemonVersionNeedsCheck")
          : activeDaemon.interval_minutes === null || activeDaemon.interval_minutes > 5
            ? t("durable.daemonCadence")
            : activeDaemon.failing.length > 0 || staleDaemonTick
              ? t("durable.daemonNeedsCheck")
              : null
    : null;
  const agentActions = (agentChat?.actions ?? []).filter(
    (action) =>
      action.module === "heinzel" &&
      (action.operation === "propose-check-in" || action.operation === "share-draft-link") &&
      action.arguments?.session_id === sessionId,
  );
  const pendingAgentActions = agentActions.filter((action) => action.status === "pending");
  const runningAgentActions = agentActions.filter(
    (action) => action.status === "running" && action.operation === "propose-check-in",
  );
  const uncertainAgentActions = agentActions.filter(
    (action) => action.status === "uncertain" && action.operation === "propose-check-in",
  );
  const approvalActions = (approvalChat?.actions ?? []).filter(
    (action) =>
      action.module === "heinzel" &&
      action.operation === "schedule-control" &&
      action.arguments?.session_id === sessionId &&
      (action.arguments?.action === "activate" ||
        action.arguments?.action === "pause" ||
        action.arguments?.action === "resume") &&
      !Object.hasOwn(action.arguments ?? {}, "approval_proof"),
  );
  const matchesCurrentSchedule = (action: (typeof approvalActions)[number]) => {
    const schedule = query.data?.schedule;
    const args = action.arguments;
    return (
      schedule !== null &&
      schedule !== undefined &&
      args !== undefined &&
      schedule.revision === args.expected_revision &&
      schedule.contract_version === args.expected_contract_version &&
      schedule.preview_hash === args.expected_preview_hash &&
      schedule.status === (args.action === "activate" ? "proposed" : args.action === "resume" ? "paused" : "active")
    );
  };
  const pendingApprovalActions = approvalActions.filter(
    (action) => action.status === "pending" && matchesCurrentSchedule(action),
  );
  const staleApprovalActions = approvalActions.filter(
    (action) => action.status === "pending" && query.data !== undefined && !matchesCurrentSchedule(action),
  );
  const runningApprovalActions = approvalActions.filter((action) => action.status === "running");
  const uncertainApprovalActions = approvalActions.filter((action) => action.status === "uncertain");
  const scheduleApprovalNeedsAttention =
    approvalChatId !== null ||
    pendingApprovalActions.length > 0 ||
    staleApprovalActions.length > 0 ||
    runningApprovalActions.length > 0;
  useEffect(() => {
    if (
      approvalChatId === null ||
      approvalQuery.isPending ||
      approvalQuery.isError ||
      approvalActions.length === 0 ||
      !approvalActions.every((action) => ["done", "failed", "declined"].includes(action.status))
    )
      return;
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.delete("approval-chat");
      return next;
    });
  }, [approvalActions, approvalChatId, approvalQuery.isError, approvalQuery.isPending, setParams]);
  /** `answer`: what has just ended. The news say what a talk changed of any Heinzel; its other cards are read anew. */
  const refreshConversation = async (answer?: SchemaSessionMessage) => {
    const changed = answer ? heinzelAnswered(client, sessionId, answer.seq) : heinzelChanged(client);
    const cards = [
      "tool-activity",
      "input-snapshot-history",
      "notification-proposals",
      "agent-proposal",
      "latest-schedule-suggestion",
      "latest-source-suggestion",
      "connected-read-set",
      "records",
    ].map((kind) => client.invalidateQueries({ queryKey: ["heinzel", kind, sessionId] }));
    await Promise.all([changed, ...cards]);
  };
  /**
   * `retry`: a message that got no answer, instead of what stands in the composer. `from`: "link-" for a text nobody
   * typed here; hz counts it as somebody else's words (ADR 0198, `passed_on` in `_connected_heard.py`).
   */
  const send = async (retry?: DurableRequest, from: "link-" | "" = "") => {
    if (agentChatUnavailable) return;
    if (recoveryBlocked || storageError) {
      setError(true);
      return;
    }
    if (running.current || (!retry && !pending && !agentPending && !text.trim() && !things.any)) return;
    if (wrongAi && !pending && !agentPending) return;
    const requestedMessage = agentPending?.message ?? pending?.message ?? text;
    if (!retry && !pending && agentPending !== null && agentChatId === null) {
      running.current = true;
      setBusy(true);
      setError(false);
      setIntentNotice(false);
      let openedChatId: string | null = agentChatId;
      let requestId = agentPending?.request_id ?? null;
      try {
        const stableRequestId = agentPending?.request_id ?? crypto.randomUUID();
        requestId = stableRequestId;
        if (!updateComposer({ agentPending: { request_id: stableRequestId, message: requestedMessage } })) {
          throw new Error("The message could not be preserved in this tab.");
        }
        setParams(
          (current) => {
            const next = new URLSearchParams(current);
            next.set("agent-open-request", stableRequestId);
            return next;
          },
          { replace: true },
        );
        const opened = await result(
          api.POST("/system/runner/chat/open-check-in", {
            params: {
              query: {
                session_id: sessionId,
                request_id: stableRequestId,
                timezone: ownZone(),
              },
            },
          }),
        );
        openedChatId = opened.id;
        rememberChat(opened);
        setParams(
          (current) => {
            const next = new URLSearchParams(current);
            next.delete("agent-open-request");
            next.set("agent-chat", opened.id);
            return next;
          },
          { replace: true },
        );
        const answered = await sendChat(opened.id, requestedMessage, () => {}, stableRequestId);
        rememberChat(answered, opened.id);
        const last = answered.messages?.at(-1);
        if (last?.role === "assistant" && last.status !== "completed") {
          if (last.status !== "pending") updateComposer({ agentPending: null });
          setScheduleError(true);
          setScheduleErrorMessage(`${last.detail} ${t("durable.agentUnavailable")}`.trim());
        } else {
          updateComposer({ agentPending: null, text: "" });
          setIntentNotice(true);
        }
      } catch (reason) {
        if (rejectedBeforeAcceptance(reason)) updateComposer({ agentPending: null });
        setError(true);
        setScheduleError(true);
        setScheduleErrorMessage(t("durable.agentUnavailable"));
        if (openedChatId !== null) {
          try {
            const current = await result(
              api.GET("/system/runner/chat/show", { params: { query: { session: openedChatId } } }),
            );
            rememberChat(current, openedChatId);
            const last = current.messages?.at(-1);
            if (last?.role === "assistant" && last.request_id === requestId && last.status !== "pending") {
              updateComposer({ agentPending: null, text: "" });
            }
          } catch {
            // The stable chat link remains available for a later inspection.
          }
        }
      } finally {
        running.current = false;
        setBusy(false);
      }
      return;
    }
    if (!retry && agentChatId !== null && agentPending !== null) {
      running.current = true;
      setBusy(true);
      setError(false);
      let requestId = agentPending?.request_id ?? null;
      try {
        const request = agentPending ?? { request_id: crypto.randomUUID(), message: requestedMessage };
        requestId = request.request_id;
        if (!agentPending && !updateComposer({ agentPending: request })) {
          throw new Error("The message could not be preserved in this tab.");
        }
        const answered = await sendChat(agentChatId, request.message, () => {}, request.request_id);
        rememberChat(answered, agentChatId);
        const last = answered.messages?.at(-1);
        if (last?.role === "assistant" && last.status !== "completed") {
          if (last.status !== "pending") updateComposer({ agentPending: null });
          setScheduleError(true);
          setScheduleErrorMessage(`${last.detail} ${t("durable.agentUnavailable")}`.trim());
        } else {
          updateComposer({ agentPending: null, text: "" });
        }
      } catch (reason) {
        if (rejectedBeforeAcceptance(reason)) updateComposer({ agentPending: null });
        setError(true);
        setScheduleError(true);
        setScheduleErrorMessage(t("durable.agentUnavailable"));
        try {
          const current = await result(
            api.GET("/system/runner/chat/show", { params: { query: { session: agentChatId } } }),
          );
          rememberChat(current, agentChatId);
          const last = current.messages?.at(-1);
          if (last?.role === "assistant" && last.request_id === requestId && last.status !== "pending") {
            updateComposer({ agentPending: null, text: "" });
          }
        } catch {
          // Keep the request id; the next click retries the same message without replaying it.
        }
      } finally {
        running.current = false;
        setBusy(false);
      }
      return;
    }
    running.current = true;
    pages.toEnd(); // a question and its answer stand at the end, wherever the person was reading
    const words = besideMessage(composer);
    const again = retry ?? (ownCutOff ? null : pending);
    const { request_id, message } = again ?? { request_id: `${from}${crypto.randomUUID()}`, message: words };
    const along = again ? again.things : things.take();
    const place_first = again ? again.place_first : things.first?.place;
    const pointed = again ? (again.pointed?.length ? { pointed: again.pointed } : {}) : pointedIn(message, signs);
    const at = again?.at ?? sentAt();
    const request: DurableRequest & { at: string } = {
      ...{ request_id, message, at },
      ...(along?.length ? { things: along } : {}),
      ...(place_first ? { place_first } : {}),
      ...pointed,
      ...(again?.accepted ? { accepted: true } : {}),
      ...(again?.steers ? { steers: true } : {}),
    };
    // The words go from the composer into the conversation, and the composer takes the next ones.
    const goes = (kept: DurableComposerState) => ({
      pending: request,
      outbox: without(kept.outbox, request_id),
      meanwhile: without(kept.meanwhile, request_id),
      text: again ? besideMessage(kept) : withoutWords(besideMessage(kept), message),
    });
    if (!updateComposer(goes, { whole: true })) {
      if (!again) things.giveBack(along);
      setError(true);
      running.current = false;
      return;
    }
    if (!again) setFirst(sessionId, null);
    setBusy(true);
    setError(false);
    setNotice(null);
    // The Heinzel's line stands there with the press; until hz has the message it says just that.
    const title = request.accepted ? "" : t("durable.status.sending");
    setLive({ requestId: request.request_id, turn: null, step: 0, title, began: Date.now() });
    let acceptedConfirmed = request.accepted === true;
    behindRun.current = false;
    const asked = { id: request_id, text: message, at, things: along, ...pointed };
    const sent: OnItsWay = { asked, gone: new AbortController(), over: false };
    onItsWay.current = sent;
    let lands = () => {};
    try {
      if (!request.accepted) {
        lands = takesOff(request_id);
        const accepted = await result(
          api.POST("/heinzel/chat", {
            middleware: sameSignIn(authority),
            body: {
              request_id: request.request_id,
              message: request.message,
              session_id: sessionId,
              when_busy: request.steers ? "steer" : "follow_up",
              ...thingIds(along),
              ...(place_first ? { place_first } : {}),
              ...pointed,
            },
          }),
        );
        if (accepted.session_id !== sessionId || accepted.request_id !== request.request_id)
          throw new Error("Invalid acknowledgement");
        acceptedConfirmed = true;
        sent.asked.seq = accepted.inbox_position;
        lands();
        if (!updateComposer({ pending: { ...request, accepted: true } }))
          throw new Error("The accepted request could not be preserved in this tab.");
        setLive((work) => work && { ...work, title: "" });
      }
      if (!authorityCurrent()) return; // signed out meanwhile: hz has it, and nobody here may hear the answer
      // Streamed: the reply shows as the model writes it. The result is the same answer the plain call returns.
      const answered = await stream<SchemaUserChatAnswer>(
        "/heinzel/answer-chat",
        {},
        (event) => {
          if (!authorityCurrent() || sent.over) return;
          if (event.event === "diagnostics") {
            const snapshot = diagnosticsEvent(event.data);
            if (snapshot)
              setDiagnostics((turns) => {
                const others = turns.filter((turn) => turn.id !== request.request_id);
                return [...others, { id: request.request_id, snapshot }].slice(-20);
              });
          }
          meanwhile.hear(event);
          if (event.event === "waits") behindRun.current = typeof event.data.request_id === "string";
          setLive((work) => (work && workAfter(work, event)) ?? work);
          room.hear(event);
          // An answer hz refused leaves the screen.
          if (event.event === "text") growing.set(grownReply(growing.text() ?? "", event) || null);
        },
        sent.gone.signal,
        { session_id: sessionId, request_id: request.request_id },
      );
      if (
        answered.session_id !== sessionId ||
        answered.request_id !== request.request_id ||
        answered.message.role !== "assistant"
      )
        throw new Error("Invalid answer acknowledgement");
      arrived(sent, answered.message);
    } catch (reason) {
      if (sent.over) return; // a Stop brought its end already
      if (behindRun.current && acceptedConfirmed) {
        // Only the wait for a run came to an end, for example because hz restarts: nothing was wrong with the message.
        // hz has it and answers it by itself, and this page looks for that as after a reload.
        await client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
        return;
      }
      if (there && isKept(reason)) {
        // It waits in this hz, which sends it once: it stands above the field until then (`ThereFoot`).
        dropPending(request.request_id);
        void client.invalidateQueries({ queryKey: keys.heinzel.kept(there.connection, sessionId) });
        void client.invalidateQueries({ queryKey: keys.heinzel.neighbours });
        return;
      }
      if (there && acceptedConfirmed && cutOnTheWay(reason)) {
        // The other computer has the message and answers it by itself, seen or not: its record is all there is to know.
        const { seq } = sent.asked;
        if (seq !== undefined)
          client.setQueryData<SchemaSessionSnapshot>(
            keys.heinzel.session(sessionId),
            (now) => now && withAsked(now, { ...sent.asked, seq }),
          );
        dropPending(request.request_id);
        await client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
        return;
      }
      const limit = acceptedConfirmed && reason instanceof ApiError && reason.code === "subscription_usage_limit";
      const why = reasonOf(reason);
      updateComposer((now) => ({
        ...(acceptedConfirmed ? {} : { outbox: notBehind(now, request_id) }),
        pending: {
          ...request,
          ...(acceptedConfirmed ? { accepted: true } : {}),
          ...(limit ? { outcome: "subscription_usage_limit" as const } : {}),
          ...(why ? { reason: why } : {}),
        },
      }));
      setError(true);
      if (aboutAccess(why)) {
        void client.invalidateQueries({ queryKey: keys.heinzel.levels });
        void client.invalidateQueries({ queryKey: keys.ai.access.list });
      }
      await client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
    } finally {
      lands();
      if (!sent.over) nothingRuns();
    }
  };
  function nothingRuns() {
    running.current = false;
    growing.set(null);
    setLive(null);
    setBusy(false);
  }
  /** The end of an answer comes through its own request or with a Stop, whichever is first; the other finds it over. */
  function arrived(sent: OnItsWay, answer: SchemaSessionMessage) {
    if (sent.over) return;
    sent.over = true;
    ended(sent.asked, answer);
    nothingRuns();
    sent.gone.abort();
  }

  /** The message whose answer runs here, for what is said into that answer. */
  const askedNow = () => (sending && onItsWay.current?.asked) || null;
  /**
   * Sends what stands in the composer. It leaves the composer with the press in any case: what can't go now waits in the
   * conversation (`outbox.ts`), so that nothing typed next is taken for it.
   */
  const sendDraft = (from: "link-" | "" = "") => {
    if (agentPending || recoveryBlocked || storageError || agentChatUnavailable) return void send(undefined, from);
    const message = besideMessage(composer);
    if ((!message.trim() && !things.any) || (wrongAi && !joinsIn)) return;
    // With something beside them, words stay in the field of the window whose answer runs: it offers no Send for them.
    if (!alone && !stopping && (sending || (runsThere && pending))) return;
    const way = firstOf(outbox) ? "waits" : wayOf(alone, stands);
    if (way === "goes") {
      if (pending) keepLeftReason(sessionId, pending.request_id, pending.reason);
      return void send(undefined, from);
    }
    const request: DurableRequest = {
      ...{ request_id: `${from}${crypto.randomUUID()}`, message, at: sentAt(), seen: seenNow() },
      ...(things.first ? { place_first: things.first.place, place_name: things.first.name } : {}),
      ...pointedIn(message, signs),
    };
    if (way === "joins") return void meanwhile.say(request, askedNow());
    // What waits since a Stop goes first, and the words written now are read along with it.
    if (way === "releases" && alone && !anyHeld(outbox)) {
      meanwhile.release(seenNow(), false);
      return void meanwhile.say(request, null);
    }
    const along = things.take();
    const waiting = { ...request, ...(along.length ? { things: along } : {}) };
    const kept = updateComposer(
      (now) => ({
        text: withoutWords(besideMessage(now), message),
        outbox: [...(now.outbox ?? []), waiting],
      }),
      { whole: true },
    );
    if (!kept) {
      things.giveBack(along);
      return setError(true);
    }
    setFirst(sessionId, null);
  };
  /** The message is settled: its words leave the composer's memory, and everything else in there stays. */
  function dropPending(id?: string) {
    updateComposer((now) => (id && now.pending?.request_id !== id ? {} : { pending: null, text: besideMessage(now) }));
  }
  /**
   * A turn has its answer. That is one step, drawn in one frame: the answer hz recorded, no line, the composer free. No
   * later read is waited for; what else the turn changed is read behind it.
   */
  function ended(asked: Asked, answer: SchemaSessionMessage) {
    const stopped = answer.ending === "stopped";
    client.setQueryData<SchemaSessionSnapshot>(
      keys.heinzel.session(sessionId),
      (now) => now && withTurn(now, asked, answer, stopped ? behind.current : undefined),
    );
    dropPending(asked.id);
    if (stopped) meanwhile.hold(true); // until the record is read, which says so too
    void refreshConversation(answer);
  }
  /**
   * Ends a turn that got no answer, then does what `done` says: a request it returns is sent. Nothing goes out while
   * the old turn may still run, and a second tap finds the first one at work.
   */
  const settle = async (
    id: string,
    acknowledged: boolean,
    begin: ReturnType<typeof useTurnAction>,
    done: (ended: Exclude<Ended, "running">) => DurableRequest | null,
  ) => {
    if (running.current) return;
    running.current = true;
    setSettling(true);
    setNotice(null);
    const action = begin();
    let next: DurableRequest | null = null;
    try {
      const ended = await leaveTurn(sessionId, id, acknowledged, action);
      if (action.current() && ended === "running") setNotice({ id, text: t("oneChat.stillRunning") });
      else if (action.current() && ended !== "running") next = done(ended);
    } catch (reason) {
      if (action.current()) setNotice({ id, text: reasonOf(reason) ?? t("oneChat.notSettled") });
    } finally {
      action.finish();
      running.current = false;
      setSettling(false);
    }
    if (next) await send(next);
    else if (authorityCurrent()) await refreshConversation();
  };
  /** The same words under a fresh id; `id`: the one they had, for it says whether the person typed them. */
  const anew = (message: string, id?: string, along?: Thing[], pointed?: SchemaPointed[] | null): DurableRequest => ({
    request_id: anewId(id),
    message,
    ...(along?.length ? { things: along } : {}),
    ...(pointed?.length ? { pointed } : {}),
  });
  const retryOwn = () => {
    if (!pending) return;
    // hz never had it, or never began to answer it: the very same request, which can only be answered once.
    if (!pending.accepted || turnState.data?.status === "pending") return void send(pending);
    void settle(pending.request_id, true, beginOwn, (ended) => {
      if (ended === "left") return anew(pending.message, pending.request_id, pending.things, pending.pointed);
      dropPending();
      return null;
    });
  };
  const leaveOwn = () => {
    if (!pending) return;
    void settle(pending.request_id, pending.accepted === true, beginOwn, (ended) => {
      setError(false);
      if (ended === "left") keepLeftReason(sessionId, pending.request_id, pending.reason);
      // Words that hz never got are not lost: they are in the composer again.
      if (ended === "unsent") {
        updateComposer((now) => givenBack(now, pending));
        things.giveBack(pending.things);
      } else dropPending();
      return null;
    });
  };
  const retryHead = () => {
    if (!foreignHead) return;
    const { id, text: message } = foreignHead;
    const shown = query.data?.messages?.find((each) => each.id === id);
    const [along, pointed] = [thingsOf(shown), shown?.pointed ?? []];
    if (headState.data?.status === "pending")
      return void send({ request_id: id, message, things: along, pointed, accepted: true });
    void settle(id, true, beginHead, (ended) => (ended === "left" ? anew(message, id, along, pointed) : null));
  };
  const leaveHead = () => {
    if (foreignHead) void settle(foreignHead.id, true, beginHead, () => null);
  };
  // The answer came after all, while this chat was not looking: it only has to be read.
  const answered = !!pending?.accepted && !busy && (ownRecorded || turnState.data?.status === "completed");
  // It is said to have failed, and the record goes on: another window, or hz itself, may have had it answered.
  const { refetch: lookAgain } = turnState;
  const saysFailed = ownWaits === "failed" && !!pending?.accepted;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each new entry of the record
  useEffect(() => {
    if (saysFailed) void lookAgain();
  }, [newestKey, saysFailed]);
  // An older hz took it and could never answer it: it is shown as not answered, and the chat goes on.
  const setAside = ownWaits !== null && turnState.data?.status === "pending" && left.has(pending?.request_id ?? "");
  const headAnswered = foreignHead !== null && headState.data?.status === "completed" ? foreignHead.id : null;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once per finished turn, not at every draw
  useEffect(() => {
    if (!answered && !headAnswered && !setAside) return;
    setError(false);
    // How it ended decides what becomes of the words behind it, so that is read first.
    const read = meanwhile.waiting.length
      ? client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) })
      : null;
    const over = () => {
      if (answered || setAside) dropPending(pending?.request_id);
      void refreshConversation();
    };
    if (read) void read.finally(over);
    else over();
  }, [answered, headAnswered, setAside]);

  // The answer that runs now, in this window or another one: the button in the place of Send stops it, and Escape does.
  // It counts from the press on Send; a Stop that comes before hz has the message is held until it has.
  const answering =
    sending || ownWaits === "answering"
      ? (pending?.request_id ?? null)
      : headWaits === "answering" && !ownRun
        ? (foreignHead?.id ?? null)
        : null;
  // What is known of the running answer. On an older page the message says so itself.
  const told = ownWaits === "answering" ? turnState : headWaits === "answering" ? headState : null;
  // hz says that it runs: words written now go to it from every window, also after a reload.
  const runsThere = !sending && told?.data?.running === true && !ownRun && !agentPending && !recoveryBlocked;
  const fieldDisabled = composerDisabled && !sending && !runsThere && (busy || !pending || !draft);
  const seen = told?.data ? workOf(told.data, told.dataUpdatedAt) : null;
  // hz says that it has ended, and the answer is still being read: what stands there stays until the answer takes its place.
  const lastSeen = useRef<Work | null>(null);
  if (seen) lastSeen.current = seen;
  const id = lastSeen.current?.requestId;
  const ends =
    !!id &&
    queued?.id === id &&
    !query.isError &&
    ((id === pending?.request_id && turnState.data?.status === "completed") ||
      (id === foreignHead?.id && (!headState.data || headState.data.status === "completed")));
  const work = sending
    ? live
    : handedOver
      ? { requestId: "", turn: null, step: 0, title: t("durable.status.sending"), began: Date.parse(handedOver.at) }
      : (seen ?? (ends ? lastSeen.current : null));
  // While a run of the Heinzel's own comes first, Stop means that run, and stands there only when it takes long.
  const runFirst = work?.behind ?? (ownRun && !busy && !handedOver && work ? foreignHead?.id : undefined);
  const long = useLong(runFirst, work?.began ?? 0);
  const stoppable = runFirst ? (long ? runFirst : null) : answering;
  const model = useChatModel(sessionId, query.data?.messages ?? NO_MESSAGES, answering !== null);
  const {
    stopping,
    failed: stopFailed,
    finishing,
    stop,
  } = useStopTurn(
    sessionId,
    stoppable ? { id: stoppable, accepted: !!runFirst || !sending || pending?.accepted === true } : null,
    composerForm,
    (id, answer) => {
      const own = onItsWay.current;
      if (answer && own?.asked.id === id && !own.over) return arrived(own, answer);
      if (answer && foreignHead?.id === id) ended({ id, text: foreignHead.text, at: foreignHead.at }, answer);
      void client.invalidateQueries({ queryKey: ["heinzel", "chat-turn-state", sessionId] });
      void refreshConversation();
    },
  );
  // By the button, by Escape: what nobody has read by now waits for the person.
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each Stop
  useEffect(() => {
    if (stopping && !runFirst) meanwhile.hold(); // after a run that was stopped the person's words go on
  }, [stopping]);
  /** Words written while an answer comes go to that answer; with something beside them they wait for one of their own. */
  const alone = !things.any && !things.first && !pointedIn(draft, signs).pointed?.length;
  const joinsIn = !!answering && !stopping && !agentPending && alone && !storageError && draft.trim() !== "";
  /** Beside a file they wait for one of their own as well, also when the answer is one of another window. */
  const goesNext = !!answering && !sending && !pending && !stopping && !composerDisabled && things.ready && things.any;
  /** What decides where the next message goes (`outbox.ts`). */
  const stands: Standing = {
    read: !!query.data && !headUnread,
    answering: !!answering && !agentPending && !storageError,
    stopping,
    flying: flies || (sending && !pending?.accepted) || (composer.meanwhile ?? []).some((each) => !each.accepted),
    own: busy || settling || (pending !== null && !ownCutOff),
    failed: headHolds,
    before: meanwhile.waiting.some((each) => !each.held && each.request_id !== pending?.request_id),
    held: meanwhile.held.length > 0 || anyHeld(outbox),
    blocked: wrongAi !== null || agentPending !== null || recoveryBlocked || storageError || agentChatUnavailable,
  };
  /** What the person has before them now: an answer that runs, how far the record goes, and the cards. */
  function seenNow(): Seen {
    const awaited = pending ? ownWaits !== "failed" && pending.request_id : headWaits !== "failed" && foreignHead?.id;
    return {
      ...{ seq: newestSeen(query.data), behind: awaited ? [awaited] : [], cards: openCards },
      ...(stopping ? { stop: true } : {}),
    };
  }
  // hz has what the record shows, whatever this window heard of it: a word of hz that got lost holds nothing up.
  const inRecord = arrivedAtHz(composer, query.data, meanwhile.flying);
  const nowInRecord =
    inRecord && [pending, ...outbox].map((each) => each && `${each.request_id} ${each.accepted}`).join();
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each message that the record shows
  useEffect(() => {
    if (!nowInRecord) return;
    updateComposer((now) => arrivedAtHz(now, query.data, flyingNow()) ?? {});
    if (inRecord?.pending) setError(false);
  }, [nowInRecord]);
  const steps = outbox.map((each) => ({
    ...{ id: each.request_id, held: each.held },
    step: nextStep(each, stands, whatCame(beforeSending(each), query.data, left, openCards)),
  }));
  const unseen = steps.flatMap(({ id, step }) => (step === "holds" ? [id] : [])).join(" ");
  const stoppedBefore = steps.some(({ step }) => step === "stopped");
  // Before it is painted, and before anything goes: what the person had not seen when they sent is no longer theirs to
  // answer by itself.
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each such message
  useLayoutEffect(() => {
    if (unseen) updateComposer((now) => ({ outbox: heldBack(now, new Set(unseen.split(" "))) }));
    if (stoppedBefore) meanwhile.hold(true);
  }, [unseen, stoppedBefore]);
  const first = firstOf(outbox);
  const firstStep = (!inRecord && steps.find(({ id }) => id === first?.request_id)?.step) || "waits";
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each message, in the moment its way is free
  useEffect(() => {
    if (!first) return;
    if (firstStep === "releases") meanwhile.release(seenNow(), false);
    if (firstStep === "joins") void meanwhile.say(first, askedNow());
    if (firstStep === "goes") {
      if (pending) keepLeftReason(sessionId, pending.request_id, pending.reason);
      void send(first);
    }
  }, [first?.request_id, firstStep]);
  // Only what this visit would still send can follow the person out. A reopened chat may show a held message
  // whose shared entry still says "queued" in the window that wrote it.
  const leaving = useRef(outbox);
  leaving.current = outbox;
  useEffect(() => {
    const leaves = onScreen(sessionId);
    return () => {
      leaves();
      void carry(client, sessionId, authority, leaving.current);
    };
  }, [authority, client, sessionId]);
  // Only the press itself can send a queued confirmation. No permission to do it later is kept, even for
  // another message released by the same press. If its way is still blocked it stays visible for the person.
  const pressedWay = (next: DurableRequest) => wayOf(isPlain(next), { ...stands, held: false });
  function sendPressed(id: string) {
    const next = firstOf(keptNow().outbox);
    if (!next || next.request_id !== id || !possibleConfirmation(next)) return;
    const way = pressedWay(next);
    if (way === "joins") void meanwhile.say(next, askedNow());
    if (way === "goes") void send(next);
  }
  const tryAgain = (id: string) => {
    if (updateComposer((now) => ({ outbox: onceMore(now, id, seenNow()) }))) sendPressed(id);
  };
  const heldBlocked = (each: DurableRequest) =>
    !!firstOf(outbox.slice(0, outbox.indexOf(each))) || pressedWay(each) === "waits";
  const sendHeld = (one?: DurableRequest) => {
    if (!one) return meanwhile.release(seenNow(), true);
    // The row may have changed in another window since the button was drawn.
    if (one.held && keptNow().outbox?.includes(one) && !heldBlocked(one)) tryAgain(one.request_id);
  };
  // hz counts the things of a message it has not been given as unsent, and a reload brings those back above the field.
  const goAlong = [pending, ...outbox].flatMap((each) => each?.things ?? []);
  const doubled = things.tiles.some((tile) => goAlong.some((thing) => thing.id === tile.key));
  // biome-ignore lint/correctness/useExhaustiveDependencies: once, when one of them stands in both places
  useEffect(() => {
    if (doubled) things.leave(goAlong);
  }, [doubled]);
  // An answer that hz was cut off in, and that had only looked, goes on as soon as hz is back (ADR 0157): asked for once
  // each time the page has read how the turn stands.
  const cut = busy || !query.data || (pending && !pending.accepted) ? null : pending ? turnState : headState;
  const goesOn = goesOnAs(cut?.data, tried);
  const wentOn = useRef({ name: "", times: 0, read: 0 });
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each such reading
  useEffect(() => {
    const at = cut?.dataUpdatedAt ?? 0;
    const { name, times, read } = wentOn.current;
    // The same reading shows again once the asking has ended, until the page has read anew: that is no second time.
    if (!goesOn || (name === goesOn && read === at)) return;
    wentOn.current = { name: goesOn, times: name === goesOn ? times + 1 : 1, read: at };
    if (wentOn.current.times > TRIES) return setTried(goesOn);
    if (pending) return void send({ ...pending, reason: undefined });
    const shown = foreignHead && query.data?.messages?.find((message) => message.id === foreignHead.id);
    if (foreignHead)
      void send({ request_id: foreignHead.id, message: foreignHead.text, things: thingsOf(shown), accepted: true });
  }, [goesOn, cut?.dataUpdatedAt]);
  // What the answer had no further step for is the next message, now that the answer is there.
  const asks = mayAsk({
    ...{ read: !!query.data && !headAnswered, own: busy || pending !== null, answering: answering !== null },
    ...{ stopping, blocked: wrongAi !== null },
  });
  const next = asks ? meanwhile.next : null;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each such message
  useEffect(() => {
    if (next) void send(next); // which takes it out of what waits
  }, [next?.request_id]);
  // The record can have the answer before its own request says so (a phone that slept, a stream gone silent): that is
  // its end, and no line says beside it that the Heinzel is still at it.
  const recorded = work?.turn
    ? query.data?.messages?.find(
        (message) => message.role === "assistant" && message.turn_id === work.turn && !message.took_in,
      )
    : undefined;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once, when the record first has it
  useEffect(() => {
    if (sending && recorded && onItsWay.current) arrived(onItsWay.current, recorded);
  }, [recorded?.id]);
  const working = atEnd && !recorded ? work : null; // the one line about it, under the newest message

  // Below an answer stands its one line. A check-in that runs, or waits for the person, stays below it; a new one is
  // begun inside the Heinzel, under Customize.
  const checkInNeeded =
    approvalChatId !== null || scheduleBusy || scheduleError || intentNotice || checkInRequest !== null;
  const checkInShown = checkInNeeded || checkInOpen || (!working && !!query.data?.schedule);
  const openCheckIn = () => {
    flushSync(() => setCheckInOpen(true));
    showInChat(checkIn.current);
    checkIn.current?.focus({ preventScroll: true });
  };
  const closeCheckIn = () => {
    setCheckInOpen(false);
    inside.button.current?.focus();
  };
  const read = query.data !== undefined;
  useSayKnown({ sessionId, room, work, stopping, turns: diagnostics, onCheckIn: read ? openCheckIn : undefined });
  // Asked for inside the Heinzel while its chat was closed: here it is now.
  useEffect(() => {
    if (read && takeCheckIn(sessionId)) openCheckIn();
  });

  const proposeCheckIn = async (): Promise<SchemaSessionSnapshot | null> => {
    if (scheduleBusy || !query.data || recoveryBlocked) return null;
    const requestId = checkInRequest ?? crypto.randomUUID();
    if (!checkInRequest && !updateComposer({ checkInRequest: requestId })) {
      setScheduleError(true);
      setScheduleErrorMessage(t("durable.preservationFailed"));
      return null;
    }
    setScheduleBusy(true);
    clearScheduleError();
    try {
      const proposed = await result(
        api.POST("/heinzel/propose-check-in", {
          body: {
            session_id: sessionId,
            request_id: requestId,
            timezone: ownZone(),
          },
        }),
      );
      updateComposer({ checkInRequest: null });
      heinzelIs(client, proposed);
      await heinzelChanged(client, [sessionId]);
      return proposed;
    } catch (reason) {
      setScheduleError(true);
      setScheduleErrorMessage(visibleScheduleError(reason));
      return null;
    } finally {
      setScheduleBusy(false);
    }
  };

  const reviewSchedule = async (scheduleOverride?: SchemaSessionSnapshot["schedule"]) => {
    const schedule = scheduleOverride ?? query.data?.schedule;
    if (
      scheduleBusy ||
      !schedule ||
      (schedule.status !== "proposed" && schedule.status !== "paused" && schedule.status !== "active")
    )
      return;
    controlRequest.current ??= params.get("approval-request") ?? crypto.randomUUID();
    const requestId = controlRequest.current;
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.set("approval-request", requestId);
        return next;
      },
      { replace: true },
    );
    setScheduleBusy(true);
    clearScheduleError();
    try {
      const chat = await result(
        api.POST("/system/runner/chat/propose-schedule-control", {
          params: {
            query: {
              durable_session: sessionId,
              request_id: requestId,
              expected_revision: schedule.revision,
              action: schedule.status === "proposed" ? "activate" : schedule.status === "paused" ? "resume" : "pause",
              expected_contract_version: schedule.contract_version,
              expected_preview_hash: schedule.preview_hash,
            },
          },
        }),
      );
      controlRequest.current = null;
      rememberChat(chat);
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          next.delete("approval-request");
          next.set("approval-chat", chat.id);
          return next;
        },
        { replace: true },
      );
    } catch (reason) {
      setScheduleError(true);
      setScheduleErrorMessage(visibleScheduleError(reason));
    } finally {
      setScheduleBusy(false);
    }
  };

  const decideSchedule = async (action: string, confirm: boolean) => {
    if (!approvalChat || scheduleBusy) return;
    setScheduleBusy(true);
    clearScheduleError();
    try {
      const updated = await result(
        confirm
          ? api.POST("/system/runner/chat/confirm", { params: { query: { session: approvalChat.id, action } } })
          : api.POST("/system/runner/chat/decline", { params: { query: { session: approvalChat.id, action } } }),
      );
      rememberChat(updated, approvalChat.id);
      const decided = updated.actions?.find((item) => item.id === action)?.status;
      if (decided === "done" || decided === "failed" || decided === "declined") forgetApprovalChat();
      if (decided === "declined") setCheckInOpen(false);
    } catch (reason) {
      setScheduleError(true);
      setScheduleErrorMessage(visibleScheduleError(reason));
      try {
        const current = await result(
          api.GET("/system/runner/chat/show", { params: { query: { session: approvalChat.id } } }),
        );
        rememberChat(current, approvalChat.id);
        const decided = current.actions?.find((item) => item.id === action)?.status;
        if (decided === "done" || decided === "failed" || decided === "declined") forgetApprovalChat();
      } catch {
        // The stored proposal remains safe; a reload can inspect it from the chat list.
      }
    } finally {
      await heinzelChanged(client);
      setScheduleBusy(false);
    }
  };

  const recoverAgentProposal = async (action: string) => {
    if (!agentChat || busy) return;
    setBusy(true);
    try {
      const updated = await result(
        api.POST("/system/runner/chat/recover", { params: { query: { session: agentChat.id, action } } }),
      );
      rememberChat(updated, agentChat.id);
      await heinzelChanged(client);
    } catch (reason) {
      setScheduleError(true);
      setScheduleErrorMessage(reason instanceof Error ? reason.message : null);
    } finally {
      setBusy(false);
    }
  };

  const authorizeScheduleForMcp = async (action: string) => {
    if (!approvalChat || scheduleBusy) return;
    setScheduleBusy(true);
    clearScheduleError();
    try {
      const updated = await result(
        api.POST("/system/runner/chat/authorize-for-mcp", {
          params: { query: { session: approvalChat.id, action } },
        }),
      );
      rememberChat(updated, approvalChat.id);
    } catch (reason) {
      setScheduleError(true);
      setScheduleErrorMessage(visibleScheduleError(reason));
    } finally {
      setScheduleBusy(false);
    }
  };

  const forgetApprovalChat = () => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.delete("approval-chat");
      return next;
    });
  };

  const recoverSchedule = async (action: string) => {
    if (!approvalChat || scheduleBusy) return;
    setScheduleBusy(true);
    clearScheduleError();
    try {
      const updated = await result(
        api.POST("/system/runner/chat/recover", {
          params: { query: { session: approvalChat.id, action } },
        }),
      );
      rememberChat(updated, approvalChat.id);
      if (updated.actions?.find((item) => item.id === action)?.status === "done") forgetApprovalChat();
      await heinzelChanged(client);
    } catch (reason) {
      setScheduleError(true);
      setScheduleErrorMessage(visibleScheduleError(reason));
      try {
        const current = await result(
          api.GET("/system/runner/chat/show", { params: { query: { session: approvalChat.id } } }),
        );
        rememberChat(current, approvalChat.id);
      } catch {
        // Keep the recovery link; a later check still cannot rerun the action.
      }
    } finally {
      setScheduleBusy(false);
    }
  };

  const heinzelName = query.data?.name ?? t("durable.title");
  const sendBlocked =
    (busy && !stopping) ||
    settling ||
    storageError ||
    recoveryBlocked ||
    agentChatUnavailable ||
    wrongAi !== null ||
    !query.data ||
    (headHolds && !stopping);
  const aiSettings = `?${new URLSearchParams([...[...params.entries()].filter(([key]) => key !== "settings"), ["settings", "ai"]])}`;
  /** The line under a message that waits: this tab's own one, or the earliest one sent elsewhere. */
  const waitingLine = (which: "own" | "head", own = true) => {
    const waits = which === "own" ? ownWaits : headWaits;
    if (waits === "answering") return working ? null : <MessageState kind="answering" />;
    const id = which === "own" ? pending?.request_id : foreignHead?.id;
    if (waits !== "failed" || !id) return null;
    const turn = which === "own" ? turnState : headState;
    const service = which === "head" && foreignHead?.origin === "daemon";
    const expired = which === "head" && foreignHead?.status === "expired";
    // Only the words can be sent anew. A message with files, or without its words, can only be left.
    const wordless = expired || (which === "head" && !!foreignHead?.attachment_ids?.length);
    const why =
      which === "own"
        ? pending?.reason
        : service
          ? t("oneChat.service")
          : expired
            ? t("oneChat.expired")
            : leftReason(sessionId, id);
    // This tab may never have heard it: a new one, or the same chat on another device.
    const reason = notice?.id === id ? notice.text : why || inShort(turn.data?.why ?? "");
    return (
      <FailureLine
        sent={which === "head" || pending?.accepted === true}
        reason={reason}
        acted={(turn.data?.tools ?? 0) > 0}
        blocked={wrongAi !== null}
        announce={(which === "own" && error) || notice?.id === id}
        // Leaving asks no AI, so one that is signed out keeps nobody from it; trying again is not offered then.
        disabled={busy || settling || recoveryBlocked || turn.isLoading || (which === "own" && sendBlocked && !wrongAi)}
        settings={
          aboutAccess(reason) && !wrongAi && pending?.outcome !== "subscription_usage_limit" ? aiSettings : undefined
        }
        own={own}
        onRetry={service || wordless ? undefined : which === "own" ? retryOwn : retryHead}
        onLeave={which === "own" ? leaveOwn : leaveHead}
      />
    );
  };
  const opened = query.data?.session_id === sessionId;
  useEffect(() => {
    if (opened) rememberHeinzel(sessionId);
  }, [opened, sessionId]);
  // The Heinzel's page holds its reviews while this conversation's reply is unsettled.
  const conversationBusy = busy || !!pending || !!agentPending || outbox.some((each) => !each.held);
  useEffect(() => {
    setConversationBusy(sessionId, conversationBusy);
    return () => setConversationBusy(sessionId, false);
  }, [sessionId, conversationBusy]);
  const look = appearanceLook(query.data?.appearance);
  useComposerFocus(composerInput, !fieldDisabled);
  // "Ask <Name>" or a Shortcut put words into the box that is shown: one writes on after them.
  useLayoutEffect(() => {
    if (added > 0 && composerInput.current) cursorToEnd(composerInput.current);
  }, [added]);
  // The message box, a Shortcut or a chat link asked to send this text at once (ADR 0170): sent once the composer shows
  // it and can send. Only what the person typed goes out as their own words.
  useEffect(() => {
    if (composerDisabled || headFirst || wrongAi) return;
    const take = () => {
      const from = takeDurableSend(sessionId, text);
      if (from) sendDraft(from === "link" ? "link-" : "");
    };
    take();
    window.addEventListener(SEND_REQUESTED, take);
    return () => window.removeEventListener(SEND_REQUESTED, take);
  });
  // A retired Heinzel or a chat that didn't load: its leftover text can't be edited, so it doesn't hold an update.
  const draftLocked = query.data?.state === "retired" || (query.isError && !query.data);
  useEffect(() => lockDraft(draftLocked), [draftLocked, lockDraft]);

  return {
    activity,
    agentActions,
    agentChat,
    agentChatId,
    agentChatQuery,
    agentChatUnavailable,
    agentPending,
    aiSettings,
    anew,
    answering,
    approvalChat,
    approvalChatId,
    approvalQuery,
    authority,
    authorityCurrent,
    authorizeScheduleForMcp,
    busy,
    cards,
    cardsBelow: below,
    checkIn,
    checkInNeeded,
    checkInShown,
    client,
    closeCheckIn,
    closeSearch,
    composerDisabled,
    composerForm,
    composerId,
    composerInput,
    daemonReadinessMessage,
    daemonStatus,
    dayStartAt,
    decideSchedule,
    diagnostics,
    draft,
    error,
    fieldDisabled,
    finishing,
    foreignHead,
    forgetApprovalChat,
    goesNext,
    grew,
    growing,
    handedOver,
    headShown,
    headWaits,
    heldBlocked,
    heinzelName,
    inputSnapshots,
    inside,
    intentNotice,
    openAt,
    openSearch: there ? undefined : openSearch,
    showFound,
    lastMessage,
    lastReply,
    joinsIn,
    sendHeld,
    left,
    list,
    listEnd,
    live,
    look,
    meanwhile,
    navigate,
    nameButton,
    newest,
    newestKey,
    newestTimed,
    onClose,
    onWay,
    onWayBegins,
    openCheckIn,
    outbox,
    ownCutOff,
    ownWaits,
    pages,
    params,
    pending,
    pendingAgentActions,
    pendingApprovalActions,
    proposeCheckIn,
    query,
    room,
    model,
    readScopedChat,
    reading,
    refreshConversation,
    recoverAgentProposal,
    recoverSchedule,
    recoveryBlocked,
    rememberChat,
    resolveRecovery,
    reviewSchedule,
    runningAgentActions,
    runningApprovalActions,
    scheduleApprovalNeedsAttention,
    scheduleBusy,
    scheduleError,
    scheduleErrorMessage,
    searchOpen,
    searchTarget,
    send,
    sendBlocked,
    sendDraft,
    sending,
    sessionId,
    setBusy,
    setError,
    setScheduleError,
    setScheduleErrorMessage,
    shareDecision,
    showEnd: toNewest,
    staleApprovalActions,
    stop,
    stopFailed,
    stoppable,
    stopping,
    storageError,
    signs,
    things,
    tryAgain,
    uncertainAgentActions,
    uncertainApprovalActions,
    updateComposer,
    waitingLine,
    work,
    working,
    wrongAi,
    zone,
  };
}

/** All of it that a part of the page may use. */
export type DurableChat = ReturnType<typeof useDurableChat>;

function DurableSessionView(props: Parameters<typeof useDurableChat>[0]) {
  const chat = useDurableChat(props);
  // Its cards are pressed where they are kept: while that computer is away there is nothing to press and to read.
  const away = useThereNow(props.sessionId)?.there === false || standsIn(chat.query.data);
  return (
    <div data-chat="" className="relative flex h-full flex-col" style={chat.inside.room}>
      <SessionHead chat={chat} />
      <SessionList chat={chat}>
        <FromHereOn of={chat.model} />
        {!away && <SessionCards chat={chat} />}
      </SessionList>
      {/* One edge under the conversation, whichever sits below it: the composer, or a retired Heinzel's line. */}
      <SessionField chat={chat} />
    </div>
  );
}
