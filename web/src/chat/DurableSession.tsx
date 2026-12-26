// A durable personal session has a different id and service from the legacy runner chat.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Settings, Square, X } from "lucide-react";
import {
  Fragment,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { flushSync } from "react-dom";
import { useLocation, useNavigate, useSearchParams } from "react-router";
import { chatKey, sendChat } from "@/api/chat";
import {
  ApiError,
  api,
  authorityMiddleware,
  problem,
  type SchemaChatSession,
  type SchemaSessionSnapshot,
  type SchemaUserChatAnswer,
} from "@/api/client";
import { useDaemonStatus } from "@/api/daemon";
import { keys } from "@/api/keys";
import { standing } from "@/api/standing";
import { type StreamEvent, stream } from "@/api/stream";
import { authorityEpoch, subscribeAuthority } from "@/api/token";
import { ActionCard } from "@/chat/ActionCard";
import { ChatDiagnostics, type Diagnostics, diagnosticsEvent } from "@/chat/ChatDiagnostics";
import { ChatSearch } from "@/chat/ChatSearch";
import { setConversationBusy } from "@/chat/conversationBusy";
import { DataQuestions } from "@/chat/DataQuestions";
import { rememberHeinzel } from "@/chat/defaultHeinzel";
import {
  anewId,
  besideMessage,
  COMPOSER_LENGTH,
  type DurableRequest,
  queuedDurableSend,
  SEND_REQUESTED,
  takeDurableSend,
  useDurableDraft,
  withoutWords,
  withWords,
} from "@/chat/durableDraft";
import { withTurn } from "@/chat/endedTurn";
import { FailureLine } from "@/chat/FailureLine";
import { aboutAccess, type Ended, leaveTurn, reasonOf } from "@/chat/failedTurn";
import { HeinzelActions } from "@/chat/HeinzelActions";
import { HeinzelHeader } from "@/chat/HeinzelHeader";
import { LeftMessage } from "@/chat/LeftMessage";
import { keepLeftReason, leftReason } from "@/chat/leftTurns";
import { MessageState } from "@/chat/MessageState";
import { DayHeading, MessageTime } from "@/chat/MessageTime";
import { ModelPolicyReviewCard, supportedPolicy } from "@/chat/ModelPolicyReviewCard";
import { ReleaseDraftReviewDetails, releaseDraftReview } from "@/chat/ReleaseDraftActivity";
import { readSession } from "@/chat/sessionQuery";
import { CONVERSATION, showInChat } from "@/chat/showInChat";
import { useStopTurn } from "@/chat/stopTurn";
import { ToolEvents } from "@/chat/ToolEvents";
import { inputComparison, TOOL_LOG_ALL, ToolLog } from "@/chat/ToolLog";
import { StopSaid, TurnEnding } from "@/chat/TurnEnding";
import { UncertainTurnRecovery, useTurnAction, useTurnState } from "@/chat/UncertainTurnRecovery";
import { useCardInView } from "@/chat/useCardInView";
import { StepsTaken, type Work, WorkingLine, workAfter, workOf } from "@/chat/WorkingLine";
import { WrongAiLine } from "@/chat/WrongAiLine";
import { NotFresh } from "@/components/common";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { PaneAction } from "@/components/PaneActions";
import { Prose } from "@/components/Prose";
import { StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { JobAsks } from "@/heinzel/jobs/JobAsks";
import { useChatFollowsRuns } from "@/heinzel/jobs/queries";
import { RunLine } from "@/heinzel/jobs/RunLine";
import { TurnChanges } from "@/heinzel/jobs/UndoChange";
import { appearanceLook } from "@/heinzel/look";
import { useWrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";
import { useCalendarZone } from "@/layout/agenda";
import { isDurableSession, useComposerFocus } from "@/lib/chatIntent";
import { dayStarts } from "@/lib/dayTime";
import { cursorToEnd } from "@/lib/growingField";
import { ownZone } from "@/lib/ownZone";
import { stayAtEnd } from "@/lib/stayAtEnd";
import { cn } from "@/lib/utils";
import { AnsweredInChat } from "@/notifications/ChatChannelSettings";
import { typed } from "@/sound/store";
import { CostLine } from "./CostLine";
import { SharedMessage, sharedItem } from "./SharedMessage";

async function result<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok && data !== undefined) return data;
  throw problem(response.status, error);
}

function savedWriteDecision(key: string): boolean {
  try {
    return sessionStorage.getItem(key) !== null;
  } catch {
    return true;
  }
}

function recordWriteDecision(key: string): boolean {
  if (savedWriteDecision(key)) return false;
  try {
    sessionStorage.setItem(key, "submitted");
    return sessionStorage.getItem(key) === "submitted";
  } catch {
    return false;
  }
}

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

function conversationJump(state: unknown, sessionId: string): string | null {
  if (!state || typeof state !== "object" || !("conversationJump" in state)) return null;
  const jump = state.conversationJump;
  return jump &&
    typeof jump === "object" &&
    "sessionId" in jump &&
    jump.sessionId === sessionId &&
    "cursor" in jump &&
    typeof jump.cursor === "string" &&
    jump.cursor.length > 0 &&
    jump.cursor.length <= 1024
    ? jump.cursor
    : null;
}

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.entries(value)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([key, item]) => `${JSON.stringify(key)}:${canonical(item)}`)
      .join(",")}}`;
  }
  return JSON.stringify(value);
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
  if (!at) return bubble;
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

/**
 * Bring the newest message to the bottom of the conversation's own scroll area. Not `scrollIntoView`: on a phone that
 * also scrolls the page under the pane, which pushes the composer below the screen.
 */
function revealNewest(box: HTMLElement | null, marker: HTMLElement | null) {
  if (!box || !marker) return;
  box.scrollTop += marker.getBoundingClientRect().bottom - box.getBoundingClientRect().bottom + 12;
}

/** The review links whose panels live on the Heinzel's page (`/heinzel/:id`), not in the chat. */
const PAGE_REVIEWS = ["contract-chat", "schedule-chat", "notification-chat", "connected-chat"] as const;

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

/** What the line under an unanswered message says: nothing yet, that it is being answered, or that it failed. */
function waitsFor(
  turn: { data?: { status: string; running?: boolean }; isPending: boolean },
  failedHere: boolean,
  justSent = false,
): "answering" | "failed" | null {
  const { data } = turn;
  if (!data) return turn.isPending && !failedHere ? null : "failed";
  if (data.status === "completed") return null;
  if ((data.status === "unresolved" && data.running) || (data.status === "pending" && justSent)) return "answering";
  return "failed";
}

/** Whether hz was cut off in this turn: it began, there is no answer, and nobody works on it any more. */
const cutOff = (turn: { data?: { status: string; running?: boolean } }): boolean =>
  turn.data?.status === "unresolved" && !turn.data.running;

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

function DurableSessionView({
  authority,
  sessionId,
  onClose,
}: {
  authority: number;
  sessionId: string;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const shareDecision = useRef<AbortController | null>(null);
  useEffect(() => () => shareDecision.current?.abort(), []);
  const [params, setParams] = useSearchParams();
  const { state: routeState } = useLocation();
  const [searchOpen, setSearchOpen] = useState(false);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const diagnosticsTrigger = useRef<HTMLButtonElement>(null);
  const [diagnostics, setDiagnostics] = useState<{ id: string; snapshot: Diagnostics }[]>([]);
  const pendingSearchJump = conversationJump(routeState, sessionId);
  const {
    state: composer,
    update: updateComposer,
    storageError,
    recoveryBlocked,
    resolveRecovery,
    setLocked: lockDraft,
    added,
  } = useDurableDraft(sessionId);
  const { text, pending, agentPending, checkInRequest } = composer;
  const [error, setError] = useState(false);
  // A failed message is being tried again or left, and what came of that if it did not work.
  const [settling, setSettling] = useState(false);
  const [notice, setNotice] = useState<{ id: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  // The reply a turn is writing, shown while it streams; the journal's final message replaces it (ADR 0122).
  const [partial, setPartial] = useState<{ requestId: string; text: string } | null>(null);
  // What the answer this window waits for is at, from its stream.
  const [live, setLive] = useState<Work | null>(null);
  const [scheduleBusy, setScheduleBusy] = useState(false);
  const [scheduleError, setScheduleError] = useState(false);
  const [scheduleErrorMessage, setScheduleErrorMessage] = useState<string | null>(null);
  const [intentNotice, setIntentNotice] = useState(false);
  const [activityLimit, setActivityLimit] = useState(20);
  const [toolLogOpen, setToolLogOpen] = useState(false);
  // Asked for in the More menu. Once there is a schedule, or something about one is open, its card shows by itself.
  const [checkInOpen, setCheckInOpen] = useState(false);
  const checkIn = useRef<HTMLElement>(null);
  const [historyCursors, setHistoryCursors] = useState<Array<string | null>>([null]);
  const historyCursor = historyCursors.at(-1) ?? null;
  const [searchJump, setSearchJump] = useState(false);
  // Each jump scrolls and focuses its message once; a refetch or poll never takes focus back from the composer.
  const [jumpRequest, setJumpRequest] = useState(0);
  const jumpDone = useRef(0);
  const startJump = useCallback((cursor: string) => {
    setSearchJump(true);
    setJumpRequest((count) => count + 1);
    setHistoryCursors([null, cursor]);
  }, []);
  const searchTarget = useRef<HTMLDivElement>(null);
  const newest = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const listEnd = useRef<ReturnType<typeof stayAtEnd> | null>(null);
  useEffect(() => {
    if (!list.current || !newest.current || typeof ResizeObserver === "undefined") return;
    listEnd.current = stayAtEnd(list.current, newest.current);
    return () => listEnd.current?.stop();
  }, []);
  // A review link to a panel of the Heinzel's page (terms, recurring turns, notices, sources) lands on that page, with
  // this chat beside it; reviews decided in the chat itself (`agent-chat`, `approval-chat`) stay here. Only the
  // arrival counts: a review link left in the address never pulls the person back from where they went next.
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [arrival] = useState(() => ({
    review: PAGE_REVIEWS.some((key) => params.has(key)),
    pathname,
    search: params.toString(),
  }));
  useEffect(() => {
    const page = `/heinzel/${sessionId}`;
    if (arrival.review && arrival.pathname !== page)
      navigate({ pathname: page, search: arrival.search }, { replace: true });
  }, [arrival, sessionId, navigate]);
  useEffect(() => {
    if (!pendingSearchJump) return;
    startJump(pendingSearchJump);
    setParams((current) => current, { replace: true, state: null });
  }, [pendingSearchJump, setParams, startJump]);
  // Escape or Close in the search field returns focus to More, which opened it.
  const focusMore = () =>
    document.querySelector<HTMLElement>(`button[aria-label="${t("oneChat.moreLabel")}"]`)?.focus();
  const closeSearch = () => {
    setSearchOpen(false);
    focusMore();
  };
  const closeDiagnostics = () => {
    setDiagnosticsOpen(false);
    diagnosticsTrigger.current?.focus({ preventScroll: true });
  };
  // A result opens its message here, or that Heinzel's chat at the message; the review links of this chat are dropped.
  const jumpTo = (target: string, cursor: string) => {
    if (!isDurableSession(target)) return;
    setSearchOpen(false);
    if (target === sessionId) {
      startJump(cursor);
      return;
    }
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const key of REVIEW_LINKS) next.delete(key);
        next.set("chat", target);
        return next;
      },
      { state: { conversationJump: { sessionId: target, cursor } } },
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
  const query = useQuery({
    queryKey: ["heinzel", "session", sessionId, ...(historyCursor ? [historyCursor] : [])],
    queryFn: () => readSession(sessionId, historyCursor ?? undefined),
    retry: false,
    placeholderData: (previous) => previous,
    // A message another surface sent (the Mac menu bar's quick entry) may still be answering: keep the page fresh
    // until its reply lands, so opening the chat mid-turn shows it without a manual check.
    refetchInterval: (current) => answeringElsewhere(current.state.data?.queue_head, pending?.request_id),
  });
  const reading = standing(query);
  useChatFollowsRuns(sessionId);
  useEffect(() => {
    if (
      searchJump &&
      jumpDone.current !== jumpRequest &&
      query.data?.messages?.length &&
      !query.isFetching &&
      !query.isPlaceholderData &&
      !query.isError
    ) {
      jumpDone.current = jumpRequest;
      searchTarget.current?.scrollIntoView?.({ block: "center" });
      searchTarget.current?.focus({ preventScroll: true });
    }
  }, [searchJump, jumpRequest, query.data, query.isFetching, query.isPlaceholderData, query.isError]);
  // Days and times in the calendar's zone, so a conversation and the calendar agree on what "Today" is.
  const zone = useCalendarZone();
  const days = (query.data?.messages ?? []).map((message) => message.at);
  const dayStartAt = dayStarts(days, zone);
  // The one tab stop is the newest message that has a time row; a newest message without a time has none.
  const newestTimed = (query.data?.messages ?? []).findLastIndex((message) => Boolean(message.at));
  const lastMessage = query.data?.messages?.at(-1);
  const newestKey = lastMessage ? `${lastMessage.seq}-${lastMessage.id}-${lastMessage.status}` : "";
  // Opening a conversation or getting a new message shows the newest one, unless the person is paging or jumping.
  // A turn of this conversation is on its way: the message was handed over and the reply is awaited.
  const sending = busy && pending !== null;
  /** Whether the newest answer was read while it was written. */
  const readAlong = useRef(false);
  useLayoutEffect(() => {
    if (partial) readAlong.current = true;
    if (partial || live) listEnd.current?.grown();
  }, [partial, live]);
  useEffect(() => {
    if (sending) readAlong.current = false;
  }, [sending]);
  useEffect(() => {
    if ((newestKey || sending) && !searchJump && historyCursors.length === 1 && !query.isPlaceholderData) {
      // Who went up while the answer grew stays there when its final message takes its place.
      if (readAlong.current && listEnd.current?.follows() === false) return;
      revealNewest(list.current, newest.current);
      listEnd.current?.shown();
    }
  }, [newestKey, sending, searchJump, historyCursors.length, query.isPlaceholderData]);
  const cards = useCardInView(sessionId, list, newest, newestKey);
  const activity = useQuery({
    queryKey: ["heinzel", "tool-activity", sessionId, activityLimit],
    queryFn: async () => {
      const page = await result(
        api.GET("/heinzel/tool-activity", { params: { query: { session_id: sessionId, limit: activityLimit } } }),
      );
      if (page.session_id !== sessionId) throw new Error("Unexpected activity session");
      return page;
    },
    retry: false,
  });
  const inputSnapshots = useQuery({
    queryKey: ["heinzel", "input-snapshot-history", sessionId],
    queryFn: async () => {
      const page = await result(
        api.GET("/heinzel/input-snapshot-history", { params: { query: { session_id: sessionId, limit: 20 } } }),
      );
      if (
        page.session_id !== sessionId ||
        page.items.length > 20 ||
        page.items.some(
          (item, index) =>
            !Number.isInteger(item.seq) ||
            item.seq <= (index === 0 ? 0 : (page.items[index - 1]?.seq ?? 0)) ||
            !/^interactive-[0-9a-f]{64}$/.test(item.turn_id) ||
            !["first", "unchanged", "changed"].includes(item.status),
        )
      )
        throw new Error("Unexpected input history");
      return page;
    },
    retry: false,
  });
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
  const turnState = useTurnState(
    sessionId,
    pending?.request_id ?? "",
    !!pending?.accepted && !busy,
    answeringElsewhere(ownHead, undefined) !== false,
  );
  // The earliest message without an answer, when this tab did not send it: another window did, or an earlier visit.
  const foreignHead = queued && queued.id !== pending?.request_id ? queued : null;
  const foreignWaits = waitingSince(foreignHead, query.data?.messages);
  const headState = useTurnState(
    sessionId,
    foreignHead?.id ?? "",
    foreignHead !== null && !busy,
    answeringElsewhere(foreignWaits, pending?.request_id) !== false,
  );
  const beginOwn = useTurnAction(sessionId, pending?.request_id ?? "");
  const beginHead = useTurnAction(sessionId, foreignHead?.id ?? "");
  // The record keeps an answered message as it was sent, so what still waits is what came after the newest reply.
  const lastReply = Math.max(
    0,
    ...(query.data?.messages ?? []).filter((message) => message.role === "assistant").map((message) => message.seq),
  );
  const left = new Set(query.data?.set_aside ?? []);
  const ownWaits =
    !pending || sending
      ? null
      : pending.accepted
        ? waitsFor(turnState, error, ownHead !== null && justSent(ownHead, turnState.dataUpdatedAt))
        : "failed";
  const headWaits = !foreignWaits || busy ? null : waitsFor(headState, false, justSent(foreignWaits));
  // A message that hz was cut off in holds nothing up: the next one goes past it and leaves it, as "Leave it" does. hz
  // records that when it answers the next one, so the composer is free, and the old message keeps its line.
  const ownCutOff = !busy && !!pending?.accepted && queued?.id === pending.request_id && cutOff(turnState);
  const headCutOff = !busy && foreignHead !== null && cutOff(headState);
  const composerDisabled =
    busy ||
    (pending !== null && !ownCutOff) ||
    agentPending !== null ||
    !query.data ||
    recoveryBlocked ||
    (foreignHead !== null && !headCutOff);
  // What was asked in another box of the app stands here before this conversation was read, and is sent once it was.
  const handedOver =
    pending || agentPending || recoveryBlocked || (query.data ? composerDisabled : query.isError)
      ? null
      : queuedDurableSend(sessionId, text);
  /** The person's words that the record doesn't show yet. */
  const onWay = query.data?.messages?.some((message) => message.id === pending?.request_id)
    ? null
    : (pending ?? handedOver);
  const onWayBegins = Boolean(onWay?.at && dayStarts([...days, onWay.at], zone).has(days.length));
  // One writes the next message while an answer comes, and what was begun is never taken away.
  const draft = handedOver ? "" : besideMessage(composer);
  const fieldDisabled = composerDisabled && !sending && (busy || !pending || !draft);
  const headShown = !!foreignHead && !!query.data?.messages?.some((message) => message.id === foreignHead.id);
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
  const refreshConversation = async () => {
    for (const kind of [
      "session",
      "tool-activity",
      "input-snapshot-history",
      "notification-proposals",
      "agent-proposal",
      "profile-proposal",
      "latest-schedule-suggestion",
      "latest-source-suggestion",
      "connected-read-set",
      "level", // it may have reached a limit in dollars
      "records",
    ])
      await client.invalidateQueries({ queryKey: ["heinzel", kind, sessionId] });
    await client.invalidateQueries({ queryKey: keys.heinzel.sessions }); // the word under the name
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
    if (running.current || (!retry && !pending && !agentPending && !text.trim())) return;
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
    const words = besideMessage(composer);
    const again = retry ?? (ownCutOff ? null : pending);
    const { request_id, message } = again ?? { request_id: `${from}${crypto.randomUUID()}`, message: words };
    const at = again?.at ?? new Date().toISOString();
    const request = { request_id, message, at, ...(again?.accepted ? { accepted: true } : {}) };
    // The words go from the composer into the conversation, and the composer takes the next ones.
    const goes = (kept: { text: string; pending: DurableRequest | null }) => ({
      pending: request,
      text: again ? besideMessage(kept) : withoutWords(besideMessage(kept), message),
    });
    if (!updateComposer(goes)) {
      setError(true);
      running.current = false;
      return;
    }
    setBusy(true);
    setError(false);
    setNotice(null);
    // The Heinzel's line stands there with the press; until hz has the message it says just that.
    const title = request.accepted ? "" : t("durable.status.sending");
    setLive({ requestId: request.request_id, turn: null, step: 0, title, began: Date.now() });
    let acceptedConfirmed = request.accepted === true;
    let seq: number | undefined;
    try {
      if (!request.accepted) {
        const accepted = await result(
          api.POST("/heinzel/chat", {
            body: {
              request_id: request.request_id,
              message: request.message,
              session_id: sessionId,
              when_busy: "follow_up",
            },
          }),
        );
        if (accepted.session_id !== sessionId || accepted.request_id !== request.request_id)
          throw new Error("Invalid acknowledgement");
        acceptedConfirmed = true;
        seq = accepted.inbox_position;
        if (!updateComposer({ pending: { ...request, accepted: true } }))
          throw new Error("The accepted request could not be preserved in this tab.");
        setLive((work) => work && { ...work, title: "" });
      }
      // Streamed: the reply shows as the model writes it. The result is the same answer the plain call returns.
      const answered = await stream<SchemaUserChatAnswer>(
        "/heinzel/answer-chat",
        {},
        (event) => {
          if (!authorityCurrent()) return;
          if (event.event === "diagnostics") {
            const snapshot = diagnosticsEvent(event.data);
            if (snapshot)
              setDiagnostics((turns) => {
                const others = turns.filter((turn) => turn.id !== request.request_id);
                return [...others, { id: request.request_id, snapshot }].slice(-20);
              });
          }
          setLive((work) => (work && workAfter(work, event)) ?? work);
          setPartial((previous) => {
            const text = grownReply(previous?.requestId === request.request_id ? previous.text : "", event);
            if (text) return { requestId: request.request_id, text };
            return event.event === "text" ? null : previous; // an answer hz refused leaves the screen
          });
        },
        undefined,
        { session_id: sessionId, request_id: request.request_id },
      );
      if (
        answered.session_id !== sessionId ||
        answered.request_id !== request.request_id ||
        answered.message.role !== "assistant"
      )
        throw new Error("Invalid answer acknowledgement");
      // The end is one step, drawn in one frame: the answer hz recorded, no line, the composer free. No later read is
      // waited for; what else the turn changed is read behind it.
      const asked = { id: request.request_id, text: message, at, seq };
      client.setQueryData<SchemaSessionSnapshot>(
        keys.heinzel.session(sessionId),
        (now) => now && withTurn(now, asked, answered.message),
      );
      dropPending();
      void refreshConversation();
    } catch (reason) {
      const limit = acceptedConfirmed && reason instanceof ApiError && reason.code === "subscription_usage_limit";
      const why = reasonOf(reason);
      updateComposer({
        pending: {
          ...request,
          ...(acceptedConfirmed ? { accepted: true } : {}),
          ...(limit ? { outcome: "subscription_usage_limit" as const } : {}),
          ...(why ? { reason: why } : {}),
        },
      });
      setError(true);
      await client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
    } finally {
      running.current = false;
      setPartial(null);
      setLive(null);
      setBusy(false);
    }
  };

  /** Sends what stands in the composer. Words that wait under their own bubble are not part of it. */
  const sendDraft = (from: "link-" | "" = "") => {
    if (!pending || !ownCutOff) return void send(undefined, from);
    if (running.current || !draft.trim()) return;
    keepLeftReason(sessionId, pending.request_id, pending.reason);
    void send(undefined, from);
  };
  /** The message is settled: its words leave the composer's memory, and everything else in there stays. */
  function dropPending() {
    updateComposer((now) => ({ pending: null, text: besideMessage(now) }));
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
  const anew = (message: string, id?: string): DurableRequest => ({ request_id: anewId(id), message });
  const retryOwn = () => {
    if (!pending) return;
    // hz never had it, or never began to answer it: the very same request, which can only be answered once.
    if (!pending.accepted || turnState.data?.status === "pending") return void send(pending);
    void settle(pending.request_id, true, beginOwn, (ended) => {
      if (ended === "left") return anew(pending.message, pending.request_id);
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
      if (ended === "unsent") updateComposer((now) => ({ pending: null, text: withWords(now.text, pending.message) }));
      else dropPending();
      return null;
    });
  };
  const retryHead = () => {
    if (!foreignHead) return;
    const { id, text: message } = foreignHead;
    if (headState.data?.status === "pending") return void send({ request_id: id, message, accepted: true });
    void settle(id, true, beginHead, (ended) => (ended === "left" ? anew(message, id) : null));
  };
  const leaveHead = () => {
    if (foreignHead) void settle(foreignHead.id, true, beginHead, () => null);
  };
  // The answer came after all, while this chat was not looking: it only has to be read.
  const answered = !!pending?.accepted && !busy && turnState.data?.status === "completed";
  const headAnswered = foreignHead !== null && headState.data?.status === "completed" ? foreignHead.id : null;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once per finished turn, not at every draw
  useEffect(() => {
    if (!answered && !headAnswered) return;
    if (answered) dropPending();
    setError(false);
    void refreshConversation();
  }, [answered, headAnswered]);

  // The answer that runs now, in this window or another one: the button in the place of Send stops it, and Escape does.
  const answering =
    (sending && pending?.accepted) || ownWaits === "answering"
      ? (pending?.request_id ?? null)
      : headWaits === "answering" && foreignHead?.origin !== "daemon"
        ? (foreignHead?.id ?? null)
        : null;
  const {
    stopping,
    failed: stopFailed,
    stop,
  } = useStopTurn(sessionId, answering, composerForm, () => {
    void client.invalidateQueries({ queryKey: ["heinzel", "chat-turn-state", sessionId] });
    void refreshConversation();
  });
  // The one line about a running answer, under the newest message. On an older page the message says so itself.
  const told = ownWaits === "answering" ? turnState : headWaits === "answering" ? headState : null;
  const work = sending
    ? live
    : handedOver
      ? { requestId: "", turn: null, step: 0, title: t("durable.status.sending"), began: Date.parse(handedOver.at) }
      : told?.data
        ? workOf(told.data, told.dataUpdatedAt)
        : null;
  const working = historyCursors.length === 1 ? work : null;

  // Below an answer stands its one line. A check-in that runs, or waits for the person, stays below it; a new one is
  // begun from the More menu.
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
    focusMore();
  };
  const answers = new Map(
    (query.data?.messages ?? []).flatMap((message) =>
      message.role === "assistant" && message.turn_id ? [[message.turn_id, message.text] as const] : [],
    ),
  );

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
      client.setQueryData(["heinzel", "session", sessionId], proposed);
      await client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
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
      await client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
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
      await client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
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
      await client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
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
    busy ||
    settling ||
    storageError ||
    recoveryBlocked ||
    agentChatUnavailable ||
    !query.data ||
    (foreignHead !== null && !headCutOff);
  const aiSettings = `?${new URLSearchParams([...[...params.entries()].filter(([key]) => key !== "settings"), ["settings", "ai"]])}`;
  const wrongAi = useWrongAi(sessionId);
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
    const reason = notice?.id === id ? notice.text : why || undefined;
    return (
      <FailureLine
        sent={which === "head" || pending?.accepted === true}
        reason={reason}
        acted={(turn.data?.tools ?? 0) > 0}
        announce={(which === "own" && error) || notice?.id === id}
        disabled={busy || settling || recoveryBlocked || turn.isLoading || (which === "own" && sendBlocked)}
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
  const conversationBusy = busy || !!pending || !!agentPending;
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
    if (composerDisabled) return;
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

  return (
    <div className="relative flex h-full flex-col">
      <HeinzelHeader
        sessionId={sessionId}
        name={heinzelName}
        look={look}
        busy={busy || handedOver !== null}
        asks={ownWaits === "failed" || headWaits === "failed"}
        locked={busy}
        searchOpen={searchOpen}
        onSearch={() => setSearchOpen((open) => !open)}
        onToolLog={() => setToolLogOpen(true)}
        onCheckIn={query.data ? openCheckIn : undefined}
        diagnosticsOpen={diagnosticsOpen}
        diagnosticsTrigger={diagnosticsTrigger}
        onDiagnostics={() => setDiagnosticsOpen((open) => !open)}
        onClose={onClose}
      />
      {diagnosticsOpen && <ChatDiagnostics turns={diagnostics} onClose={closeDiagnostics} />}
      {toolLogOpen && (
        <ToolLog
          items={activity.isError ? null : activity.data?.items}
          limit={activityLimit}
          onMore={() => setActivityLimit(TOOL_LOG_ALL)}
          reads={inputSnapshots.isError ? null : inputSnapshots.data?.items}
          answers={answers}
          onClose={() => setToolLogOpen(false)}
        />
      )}
      <StopSaid stopping={stopping} last={lastMessage} />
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
        {(historyCursors.length > 1 || query.data?.has_more) && (
          <nav aria-label="Conversation history" className="space-y-2 rounded border border-border p-2 text-sm">
            {query.isFetching || query.isPlaceholderData ? (
              <p role="status">Loading this message page…</p>
            ) : query.isError ? (
              <div className="space-y-2" role="alert">
                <p>This message page could not be loaded. You can retry or return to an earlier page.</p>
                <Button type="button" size="sm" variant="outline" onClick={() => void query.refetch()}>
                  Retry message page
                </Button>
              </div>
            ) : query.data ? (
              <p>
                {query.data.has_more
                  ? "More messages follow this page, including any newer queued messages."
                  : "You are viewing the latest message page."}
              </p>
            ) : null}
            <div className="flex flex-wrap gap-2">
              {historyCursors.length > 1 && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={query.isFetching || busy}
                  onClick={() => {
                    setSearchJump(false);
                    setHistoryCursors((cursors) => cursors.slice(0, -1));
                  }}
                >
                  Earlier messages
                </Button>
              )}
              {query.data?.has_more && typeof query.data.next_cursor === "string" && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={query.isFetching || busy || historyCursors.includes(query.data.next_cursor)}
                  onClick={() => {
                    const next = query.data?.next_cursor;
                    if (typeof next === "string" && next && !historyCursors.includes(next)) {
                      setSearchJump(false);
                      setHistoryCursors((cursors) => [...cursors, next]);
                    }
                  }}
                >
                  Newer messages
                </Button>
              )}
            </div>
          </nav>
        )}
        {query.data && !query.data.messages?.length && !busy && !onWay && historyCursors.length === 1 && (
          <div className="flex flex-col items-center gap-2 py-6 text-center text-sm text-muted-foreground">
            <HeinzelAvatar {...look} className="h-24 w-16" />
            <p>{t("durable.empty", { name: heinzelName })}</p>
          </div>
        )}
        {query.data?.messages?.map((message, index) => {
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
          const found = searchJump && index === 0 && !query.isFetching && !query.isPlaceholderData;
          // Who speaks decides the side and the label: the person on the right, everyone else on the left.
          const speaker = speakerOf(message);
          const own = speaker === "you";
          // While the next message is being answered, the one it went past is left already.
          const passed = sending && message.id === foreignHead?.id;
          const isHead = message.id === foreignHead?.id && !passed;
          const isLeft = (left.has(message.id) || passed) && message.id !== pending?.request_id;
          // Tried again: the same words follow, so the attempt that was set aside is not shown as a second message.
          const follows = query.data?.messages?.slice(index + 1).find((next) => next.role === "user");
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
                  answered={query.data?.messages?.[index + 1]?.role === "assistant"}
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
                    message.id === lastMessage?.id && !query.data?.has_more && !composerDisabled && !wrongAi?.limit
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
                    sent={(query.data?.messages ?? [])
                      .slice(index + 1)
                      .some((next) => next.role === "user" && next.text === message.text)}
                    onRetry={() => void send(anew(message.text, message.id))}
                  />
                ) : own &&
                  message.seq > lastReply &&
                  message.status === "pending" &&
                  (query.data?.messages ?? []).some(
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
                      void client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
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
                <div
                  data-message-speaker="heinzel"
                  data-streaming=""
                  aria-busy="true"
                  className="break-words rounded-lg border border-border px-3 py-2"
                >
                  <p className="text-xs font-medium">{heinzelName}</p>
                  <Prose state="writing">{partial.text}</Prose>
                </div>
              )}
              {working && <WorkingLine sessionId={sessionId} name={heinzelName} work={working} stopping={stopping} />}
            </div>
          </div>
        )}
        <div ref={newest} data-newest="" aria-hidden="true" />
        {(query.data?.pending_actions ?? []).map((action) => (
          <section
            key={action.id}
            aria-label="Action awaiting review"
            className="space-y-1 rounded border border-border p-3 text-sm"
          >
            <h3 className="font-medium">{action.preview?.title || "Action proposal"}</h3>
            <p>Status: {action.status === "pending" ? "Waiting for approval" : action.status}</p>
            {action.preview?.target && <p>Target: {action.preview.target}</p>}
            {action.preview?.before && <p className="whitespace-pre-wrap">Before: {action.preview.before}</p>}
            {action.preview?.after && <p className="whitespace-pre-wrap">Draft: {action.preview.after}</p>}
            {action.preview?.diff && <p className="whitespace-pre-wrap">Changes: {action.preview.diff}</p>}
            <p>Approval for this durable action is not available here yet.</p>
          </section>
        ))}
        {agentChatId && agentChatQuery.isPending && <p role="status">{t("durable.agentLoading")}</p>}
        {agentChatId && !agentChatQuery.isPending && agentChatUnavailable && (
          <p role="alert">{t("durable.agentUnavailable")}</p>
        )}
        {agentChat?.messages?.map((message) => (
          <p key={`${message.role}-${message.request_id ?? message.at}`} className="whitespace-pre-wrap text-sm">
            <strong>{message.role}:</strong> {message.text || message.detail}
            {message.status && message.status !== "completed" && <span> ({message.status})</span>}
            {message.tools && Object.keys(message.tools).length > 0 && (
              <span className="block">
                Tools used:{" "}
                {Object.entries(message.tools)
                  .map(([name, count]) => `${name} (${count})`)
                  .join(", ")}
              </span>
            )}
          </p>
        ))}
        {[agentChat, approvalChat]
          .filter((chat, index, all) => chat && all.findIndex((item) => item?.id === chat.id) === index)
          .flatMap((chat) =>
            (chat?.actions ?? []).map((action) => (
              <ModelPolicyReviewCard
                key={`${chat?.id}-${action.id}`}
                action={action}
                reads={[chat?.id === agentChatId ? agentChatQuery : approvalQuery]}
                sessionId={sessionId}
                busy={busy}
                onConfirm={() => {
                  if (!chat || busy) return;
                  void (async () => {
                    setBusy(true);
                    setError(false);
                    try {
                      const args = action.arguments;
                      if (!args || typeof args.request_id !== "string" || !supportedPolicy(args.review))
                        throw new Error("This model policy cannot be confirmed.");
                      const current = await result(
                        api.GET("/heinzel/model-policy", {
                          params: { query: { session_id: sessionId, request_id: args.request_id } },
                        }),
                      );
                      if (
                        current.session_id !== sessionId ||
                        current.status !== "proposed" ||
                        canonical(current.proposal) !== canonical(args.review) ||
                        !supportedPolicy(current.proposal)
                      )
                        throw new Error("The model policy changed; review it again.");
                      const updated = await result(
                        api.POST("/system/runner/chat/confirm", {
                          params: { query: { session: chat.id, action: action.id } },
                        }),
                      );
                      rememberChat(updated, chat.id);
                    } catch {
                      setError(true);
                      try {
                        const updated = await result(
                          api.GET("/system/runner/chat/show", {
                            params: { query: { session: chat.id } },
                          }),
                        );
                        rememberChat(updated, chat.id);
                      } catch {
                        // Keep the action available for an explicit later inspection, without retrying confirmation.
                      }
                    } finally {
                      setBusy(false);
                    }
                  })();
                }}
              />
            )),
          )}
        <DataQuestions
          sessionId={sessionId}
          name={query.data?.name}
          newest={newestKey}
          // An own message that is not settled yet comes first: going on would take its place.
          busy={busy || pending !== null}
          onGoOn={(request) => void send({ ...request, accepted: true })}
        />
        <div ref={cards} className="empty:hidden">
          <JobAsks sessionId={sessionId} name={heinzelName} look={look} refresh={newestKey} />
        </div>
        <HeinzelActions sessionId={sessionId} name={query.data?.name} refresh={newestKey} />
        {pendingAgentActions.length > 0 && (
          <ol className="space-y-2">
            {pendingAgentActions.map((action) => {
              const isShare = action.operation === "share-draft-link";
              const shareReview = isShare ? releaseDraftReview(action, sessionId) : undefined;
              if (isShare && !shareReview) {
                return (
                  <li key={action.id} role="alert">
                    The exact release draft share review is unavailable. Open a fresh review from draft activity.
                  </li>
                );
              }
              const decisionKey = isShare ? `hz.draft-share-decision:${sessionId}:${agentChat?.id}:${action.id}` : null;
              if (decisionKey && savedWriteDecision(decisionKey)) {
                return (
                  <li key={action.id} className="space-y-2" role="status">
                    <p>Draft share decision submitted. Check the recorded outcome before taking another action.</p>
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => void agentChatQuery.refetch()}>
                      Check outcome
                    </Button>
                  </li>
                );
              }
              return (
                <ActionCard
                  key={`${agentChat?.id}-${action.id}`}
                  action={action}
                  reads={[agentChatQuery]}
                  busy={busy}
                  proposalTitle={isShare ? "Review release draft share" : t("durable.scheduleActionTitle")}
                  reviewDetails={shareReview && <ReleaseDraftReviewDetails review={shareReview} />}
                  onDecide={(confirm) => {
                    if (!agentChat || busy || (isShare && (!authorityCurrent() || shareDecision.current))) return;
                    if (decisionKey && !recordWriteDecision(decisionKey)) {
                      setScheduleError(true);
                      setScheduleErrorMessage("Couldn’t safely record the draft share decision. No request was sent.");
                      return;
                    }
                    const controller = isShare ? new AbortController() : undefined;
                    if (controller) shareDecision.current = controller;
                    const decisionCurrent = () => !controller || (!controller.signal.aborted && authorityCurrent());
                    const authorityOptions = controller
                      ? { middleware: authorityMiddleware(authority), signal: controller.signal }
                      : {};
                    void (async () => {
                      setBusy(true);
                      try {
                        const updated = await result(
                          confirm
                            ? api.POST("/system/runner/chat/confirm", {
                                params: { query: { session: agentChat.id, action: action.id } },
                                ...authorityOptions,
                              })
                            : api.POST("/system/runner/chat/decline", {
                                params: { query: { session: agentChat.id, action: action.id } },
                                ...authorityOptions,
                              }),
                        );
                        if (!decisionCurrent()) return;
                        if (isShare) {
                          const recorded = updated.actions?.find((item) => item.id === action.id);
                          if (
                            recorded?.module !== action.module ||
                            recorded.operation !== action.operation ||
                            canonical(recorded.arguments) !== canonical(action.arguments)
                          ) {
                            throw new Error("The response did not match the reviewed draft share.");
                          }
                          await client.invalidateQueries({ queryKey: ["heinzel", "release-draft-activity"] });
                        }
                        if (!decisionCurrent()) return;
                        rememberChat(updated, agentChat.id);
                        await client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
                      } catch (reason) {
                        if (!decisionCurrent()) return;
                        setScheduleError(true);
                        setScheduleErrorMessage(reason instanceof Error ? reason.message : null);
                        try {
                          const current = await readScopedChat(agentChat.id, controller?.signal);
                          if (!decisionCurrent()) return;
                          rememberChat(current, agentChat.id);
                          await client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] });
                        } catch {
                          // Keep the recovery link; a later reload reads the same action without replaying it.
                        }
                      } finally {
                        if (!controller || shareDecision.current === controller) {
                          if (controller) shareDecision.current = null;
                          setBusy(false);
                        }
                      }
                    })();
                  }}
                />
              );
            })}
          </ol>
        )}
        {agentActions
          .filter(
            (action) => action.operation === "share-draft-link" && ["running", "uncertain"].includes(action.status),
          )
          .map((action) => (
            <div key={action.id} role="status" className="space-y-2 rounded border border-warn p-3 text-sm">
              <p>Draft share outcome is unresolved. Check the recorded outcome before taking another action.</p>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void agentChatQuery.refetch()}>
                Check outcome
              </Button>
            </div>
          ))}
        {runningAgentActions.map((action) => (
          <div key={`agent-${action.id}`} className="space-y-2 rounded border border-warn p-3 text-sm" role="status">
            <p>{t("durable.proposalInterrupted")}</p>
            <Button type="button" size="sm" disabled={busy} onClick={() => void recoverAgentProposal(action.id)}>
              {t("durable.proposalCheckOutcome")}
            </Button>
          </div>
        ))}
        {uncertainAgentActions.map((action) => (
          <p key={`agent-${action.id}`} className="text-sm text-bad" role="alert">
            {action.result || t("durable.proposalOutcomeUnknown")}
          </p>
        ))}
        {query.data && checkInShown && (
          <section
            ref={checkIn}
            tabIndex={-1}
            aria-label={t("durable.schedule")}
            className="space-y-2 rounded-lg border border-border p-3 outline-none"
          >
            <div className="flex items-center justify-between">
              <h3 className="font-medium">{t("durable.schedule")}</h3>
              {!query.data.schedule && !checkInNeeded && (
                <PaneAction ghost icon={X} onClick={closeCheckIn}>
                  {t("durable.scheduleClose")}
                </PaneAction>
              )}
            </div>
            {query.data.schedule ? (
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
                <dt>{t("durable.scheduleStatus")}</dt>
                <dd>{query.data.schedule.status}</dd>
                <dt>{t("durable.scheduleCadence")}</dt>
                <dd>{query.data.schedule.summary}</dd>
              </dl>
            ) : (
              <p className="text-sm text-muted-foreground">{t("durable.scheduleEmpty")}</p>
            )}
            {daemonReadinessMessage && (
              <p className="text-sm text-warn" role="status">
                {daemonReadinessMessage}{" "}
                <PaneAction to="/?settings=daemon" icon={Settings} className="align-middle">
                  {t("durable.daemonSettings")}
                </PaneAction>
              </p>
            )}
            {query.data.schedule?.status === "active" && daemonStatus.isError && (
              <p className="text-sm text-warn" role="status">
                {t("durable.daemonStatusUnavailable")}{" "}
                <PaneAction to="/?settings=daemon" icon={Settings} className="align-middle">
                  {t("durable.daemonSettings")}
                </PaneAction>
              </p>
            )}
            {/* Pause and resume are on the Heinzel's page (Pause or retire); only a proposal is reviewed here. */}
            {query.data.schedule?.status === "proposed" &&
            !scheduleApprovalNeedsAttention &&
            uncertainApprovalActions.length === 0 ? (
              <Button type="button" size="sm" disabled={scheduleBusy} onClick={() => void reviewSchedule()}>
                {scheduleBusy ? t("durable.scheduleWorking") : t("durable.scheduleReview")}
              </Button>
            ) : !query.data.schedule ? (
              <Button
                type="button"
                size="sm"
                disabled={
                  scheduleBusy ||
                  recoveryBlocked ||
                  storageError ||
                  agentPending !== null ||
                  pendingAgentActions.length > 0 ||
                  runningAgentActions.length > 0 ||
                  uncertainAgentActions.length > 0
                }
                onClick={() => void proposeCheckIn()}
              >
                {scheduleBusy ? t("durable.scheduleWorking") : t("durable.schedulePropose")}
              </Button>
            ) : null}
            {approvalChat && pendingApprovalActions.length > 0 && (
              <ol className="space-y-2">
                {pendingApprovalActions.map((action) => (
                  <ActionCard
                    key={`${approvalChat.id}-${action.id}`}
                    action={action}
                    // It is offered for the schedule as the conversation told it, so both have to be fresh.
                    reads={[approvalQuery, query]}
                    busy={scheduleBusy}
                    proposalTitle={
                      action.arguments?.action === "pause"
                        ? t("durable.pauseActionTitle")
                        : action.arguments?.action === "resume"
                          ? t("durable.resumeActionTitle")
                          : t("durable.scheduleActionTitle")
                    }
                    onDecide={(confirm) => void decideSchedule(action.id, confirm)}
                    onAuthorizeMcp={
                      action.arguments?.action === "pause" ? undefined : () => void authorizeScheduleForMcp(action.id)
                    }
                  />
                ))}
              </ol>
            )}
            {staleApprovalActions.map((action) => (
              <div key={action.id} className="space-y-2 rounded border border-warn p-3 text-sm" role="alert">
                <p>{t("durable.scheduleReviewStale")}</p>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={scheduleBusy}
                  onClick={() => void decideSchedule(action.id, false)}
                >
                  {t("durable.scheduleDiscardStale")}
                </Button>
              </div>
            ))}
            {runningApprovalActions.map((action) => (
              <div key={action.id} className="space-y-2 rounded border border-warn p-3 text-sm" role="status">
                <p>{t("durable.scheduleApprovalInterrupted")}</p>
                <Button type="button" size="sm" disabled={scheduleBusy} onClick={() => void recoverSchedule(action.id)}>
                  {scheduleBusy ? t("durable.scheduleWorking") : t("durable.scheduleCheckOutcome")}
                </Button>
              </div>
            ))}
            {uncertainApprovalActions.length > 0 && (
              <div className="space-y-2" role="alert">
                {uncertainApprovalActions.map((action) => (
                  <p key={action.id} className="text-sm text-bad">
                    {action.result || t("durable.scheduleOutcomeUnknown")}
                  </p>
                ))}
                <Button type="button" size="sm" variant="outline" onClick={forgetApprovalChat}>
                  {t("durable.scheduleRecoveryAcknowledged")}
                </Button>
              </div>
            )}
            {approvalChatId && approvalQuery.isPending && <p role="status">{t("durable.scheduleLoadingReview")}</p>}
            {approvalChatId && !approvalQuery.isPending && !approvalChat && (
              <p role="alert">{t("durable.scheduleReviewFailed")}</p>
            )}
            {intentNotice && <p role="status">{t("durable.scheduleIntentPrepared")}</p>}
            {scheduleError && <p role="alert">{scheduleErrorMessage || t("durable.scheduleFailed")}</p>}
          </section>
        )}
      </div>
      {/* One edge under the conversation, whichever sits below it: the composer, or a retired Heinzel's line. */}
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
    </div>
  );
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
