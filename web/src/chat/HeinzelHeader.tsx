// The chat's one bar: the way back where the chat has the whole screen, the picture that leads to all that can be
// changed about this Heinzel, its name with ▾ that opens your Heinzels, the search of this chat, New Heinzel and
// deleting this one for good, "Look inside", and Close. Under the name stands what it does right now, and nothing at all
// while nothing is going on.
// The list keeps the keyboard path of the session switcher: Escape closes it and the focus returns; Tab out closes too.
import { Brain, ChevronDown, type LucideIcon, Plus, Search, Trash2, X } from "lucide-react";
import { type ReactNode, type RefObject, useContext, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { useHeinzelSessions } from "@/api/queries";
import type { SchemaSessionSummary } from "@/api/schema";
import { doingWords, isSending } from "@/chat/inside/doing";
import { FACE_RING, FacePress, faceSize, SMALL_PENCIL } from "@/chat/inside/FacePress";
import { goesOn, largeIn, OPEN } from "@/chat/inside/parts";
import { ChatPlaceContext, type InsideControl } from "@/chat/inside/place";
import { WayBack } from "@/chat/inside/WayBack";
import { useThereNow } from "@/chat/there/ThereFoot";
import type { Work } from "@/chat/WorkingLine";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { ActivityFace } from "@/heinzel/ActivityFace";
import { activityPose, sessionWord } from "@/heinzel/activity";
import { DeleteForGood } from "@/heinzel/DeleteForGood";
import { moodHere, moodWord, tellsMood } from "@/heinzel/mood";
import { NeighbourRows } from "@/heinzel/NeighbourRow";
import { t } from "@/i18n";
import { useNewestParams, useSearchParams } from "@/lib/address";
import { clearChatLink, createDraftPath } from "@/lib/chatIntent";
import { cn } from "@/lib/utils";

const ACTIVITY_POLL_MS = 20_000;

type Props = {
  sessionId: string;
  name: string;
  look: HeinzelLook;
  /** A turn is on its way: the face thinks. At rest the face is awake in an open chat (owner default). */
  busy: boolean;
  /** A message without an answer waits for the person to try again or leave it. */
  asks?: boolean;
  /** The answer that runs now, in this window or another one, and whether it was asked to stop. */
  work?: Work | null;
  stopping?: boolean;
  /** Where its check-in stands: once that changes, the list says anew what waits for the person. */
  schedule?: string;
  inside: InsideControl;
  /** The button with the name, whose menu opens the search. */
  nameButton: RefObject<HTMLButtonElement | null>;
  /** Absent where the chat can't be searched from here. */
  onSearch?: () => void;
  onClose: () => void;
  /** Switching is held while a profile save is in flight, as the old "Back to chat" was. */
  locked?: boolean;
};

/** What the list knows and the window doesn't: a job that runs, a question that waits, a pause. */
function listWord(session: SchemaSessionSummary | undefined): string | null {
  if (!session) return null;
  if (session.state === "retired") return sessionWord(session);
  const mood = moodHere(session.mood);
  switch (session.activity) {
    case "waiting_for_you":
      return t("head.waits");
    case "working":
      return t("head.job");
    case "paused":
    case "stuck":
    case "overloaded":
    case "waiting_on_others":
      return sessionWord(session);
    default:
      return mood && tellsMood(mood) ? moodWord(mood) : null; // when it is calm its face says enough
  }
}

/** Close a popover on a press outside it. */
function useDismiss(open: boolean, setOpen: (open: boolean) => void, box: RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", outside);
    return () => window.removeEventListener("mousedown", outside);
  }, [open, setOpen, box]);
}

function Menu({
  open,
  setOpen,
  trigger,
  label,
  children,
  button,
}: {
  open: boolean;
  setOpen: (open: boolean) => void;
  trigger: RefObject<HTMLButtonElement | null>;
  label: string;
  children: ReactNode;
  button: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  useDismiss(open, setOpen, box);
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: it only watches the focus leave the list
    <div
      ref={box}
      className="relative flex min-w-0 items-center"
      // Tab out of the list closes it, as Escape does, so the keyboard never leaves a menu open behind it.
      onBlur={(event) => {
        if (open && event.relatedTarget && !box.current?.contains(event.relatedTarget as Node)) setOpen(false);
      }}
    >
      {button}
      {open && (
        <AnchoredPopover
          into="first"
          onClose={() => setOpen(false)}
          anchor={trigger}
          role="dialog"
          aria-label={label}
          className="w-72"
        >
          {children}
        </AnchoredPopover>
      )}
    </div>
  );
}

const rowClass =
  "flex min-h-11 w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-ui hover:bg-accent [&_svg]:text-icon";

/** One entry of the menu at the name. */
function MenuRow({
  icon: Icon,
  onClick,
  pressed,
  children,
}: {
  icon: LucideIcon;
  onClick: () => void;
  pressed?: boolean;
  children: ReactNode;
}) {
  return (
    <button type="button" className={rowClass} aria-pressed={pressed} onClick={onClick}>
      <Icon aria-hidden className="size-4" />
      {children}
    </button>
  );
}

export function HeinzelHeader({
  sessionId,
  name,
  look,
  busy,
  asks = false,
  work = null,
  stopping = false,
  schedule,
  inside,
  nameButton: switchTrigger,
  onSearch,
  onClose,
  locked = false,
}: Readonly<Props>) {
  const { back } = useContext(ChatPlaceContext);
  const [switchOpen, setSwitchOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  // The state word follows the backend while the chat stays open: asked again every 20 s and when a turn ends.
  const sessions = useHeinzelSessions(true, ACTIVITY_POLL_MS);
  const { refetch } = sessions;
  // Opening the list asks again: a Heinzel made elsewhere (the Heinzels page, the CLI) shows at once.
  useEffect(() => {
    if (switchOpen) void refetch();
  }, [switchOpen, refetch]);
  const lives = useThereNow(sessionId);
  const [params, setParams] = useSearchParams();
  const newest = useNewestParams();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const heinzels = (sessions.data?.sessions ?? []).filter(
    (item) => item.state !== "retired" || item.session_id === sessionId,
  );
  const [turn, setTurn] = useState({ busy, endedAt: 0 });
  if (turn.busy !== busy) setTurn({ busy, endedAt: busy ? turn.endedAt : Date.now() });
  const { endedAt } = turn;
  useEffect(() => {
    if (endedAt) void refetch();
  }, [endedAt, refetch]);
  // A yes or a no here settles what waits for the person: the word goes with it, not at the next round.
  const lastSchedule = useRef(schedule);
  useEffect(() => {
    if (lastSchedule.current && lastSchedule.current !== schedule) void refetch();
    lastSchedule.current = schedule;
  }, [schedule, refetch]);
  const listed = (sessions.data?.sessions ?? []).find((item) => item.session_id === sessionId);
  // A list read while the answer was written still says "Working": the answer is there, so that is over.
  const past = listed?.activity === "working" && !busy && sessions.dataUpdatedAt <= endedAt;
  const current = listed && past ? { ...listed, activity: "idle" as const } : listed;
  // A turn on its way is work: face and word say so together, whatever the list last said about a quiet Heinzel.
  const quiet = !current || ["idle", "asleep", "proud"].includes(current.activity);
  // A message without an answer waits for a word from the person: nobody works on it, whatever the list still says.
  const own = busy
    ? quiet
      ? "working"
      : null
    : asks && (quiet || current?.activity === "working" || current?.activity === "stuck")
      ? "waiting_for_you"
      : null;
  const shown = own ?? current?.activity;
  const doing =
    busy || work || stopping
      ? isSending(work) && !stopping
        ? "" // the line below the message says it
        : doingWords(work, stopping)
      : own === "waiting_for_you"
        ? t("head.waitsAnswer")
        : lives
          ? t(lives.there ? "workspaces.livesOn" : "workspaces.off", { name: lives.name })
          : listWord(current);
  const choose = (id: string) => {
    setSwitchOpen(false);
    switchTrigger.current?.focus();
    if (id === sessionId) return;
    if (largeIn(pathname) !== null) {
      // The large view goes along, with the same tab.
      const next = newest();
      clearChatLink(next);
      next.delete(OPEN);
      navigate({ pathname: `/heinzel/${id}`, search: next.toString() }, { replace: true, state: goesOn() });
      return;
    }
    setParams((current) => {
      const next = new URLSearchParams(current);
      clearChatLink(next);
      next.set("chat", id);
      return next;
    });
  };
  return (
    <div className="chat-panel-header @container flex h-12 shrink-0 items-center gap-0.5 border-b border-border px-2">
      <WayBack />
      <h2 className="sr-only">{name}</h2>
      <FacePress
        name={name}
        button={inside.picture}
        onPress={lives ? undefined : () => inside.go("customize", "who")}
        className={cn("size-11", faceSize.head)}
        pencil={cn("right-0.5 bottom-0.5 size-4", SMALL_PENCIL)}
      >
        <HeinzelAvatar
          view="bust"
          {...look}
          state={activityPose(shown, true)}
          mood={moodHere(current?.mood)}
          className={cn("size-8 overflow-hidden", FACE_RING)}
        />
      </FacePress>
      <Menu
        open={switchOpen}
        setOpen={setSwitchOpen}
        trigger={switchTrigger}
        label={t("oneChat.heinzels")}
        button={
          <button
            ref={switchTrigger}
            type="button"
            data-pane-action
            disabled={locked}
            onClick={() => setSwitchOpen((value) => !value)}
            aria-haspopup="dialog"
            aria-expanded={switchOpen}
            // The name starts with what the button shows, the name and what it does (WCAG 2.5.3, label in name).
            aria-label={doing ? t("head.switchDoing", { name, word: doing }) : t("head.switch", { name })}
            data-activity={shown ?? "idle"}
            className="flex h-11 min-w-0 items-center gap-2 rounded-lg px-1.5 text-left hover:bg-accent/70 disabled:opacity-50"
          >
            <span className="min-w-0">
              <span className="block truncate text-[15px] leading-tight font-medium">{name}</span>{" "}
              {doing && (
                <span
                  id={`${sessionId}-activity`}
                  className="block truncate text-ui-sm leading-tight text-muted-foreground"
                >
                  {doing}
                </span>
              )}
            </span>
            <ChevronDown aria-hidden className="size-3.5 shrink-0 text-icon" />
          </button>
        }
      >
        <h3 className="px-2.5 pt-1 pb-1 text-ui-sm text-muted-foreground">{t("oneChat.heinzels")}</h3>
        {sessions.isPending && <p className="px-2.5 py-1.5 text-ui-sm text-muted-foreground">{t("state.loading")}</p>}
        {sessions.isError && (
          <p role="status" className="px-2.5 py-1.5 text-ui-sm">
            {t("oneChat.loadError")}
          </p>
        )}
        <ul className="max-h-80 overflow-y-auto">
          {heinzels.map((item) => (
            <li key={item.session_id}>
              <button
                type="button"
                onClick={() => choose(item.session_id)}
                aria-current={item.session_id === sessionId || undefined}
                className={cn(rowClass, item.session_id === sessionId && "bg-accent text-accent-foreground")}
              >
                <ActivityFace
                  appearance={item.appearance}
                  activity={item.activity}
                  mood={item.mood}
                  awake={item.session_id === sessionId}
                  className="size-7 shrink-0 overflow-hidden"
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{item.name}</span>
                  <span className="block truncate text-ui-sm text-muted-foreground">
                    {sessionWord(item, item.session_id === sessionId)}
                  </span>
                </span>
              </button>
            </li>
          ))}
          <NeighbourRows />
        </ul>
        <hr className="my-1 border-border" />
        {onSearch && (
          <MenuRow
            icon={Search}
            onClick={() => {
              setSwitchOpen(false);
              onSearch();
            }}
          >
            {t("head.search")}
          </MenuRow>
        )}
        <MenuRow
          icon={Plus}
          onClick={() => {
            setSwitchOpen(false);
            navigate(createDraftPath(params));
          }}
        >
          {t("oneChat.new")}
        </MenuRow>
        {/* One that lives elsewhere is deleted there (ADR 0243). */}
        {!lives && (
          <MenuRow
            icon={Trash2}
            onClick={() => {
              setSwitchOpen(false);
              setDeleting(true);
            }}
          >
            {t("gone.open", { name })}
          </MenuRow>
        )}
      </Menu>
      {deleting && (
        <DeleteForGood
          sessionId={sessionId}
          name={name}
          retired={listed?.state === "retired"}
          opener={switchTrigger}
          onClose={() => setDeleting(false)}
          onGone={() => {
            setDeleting(false);
            // Its large view goes with it.
            if (largeIn(pathname) === sessionId) return navigate("/heinzel", { replace: true });
            onClose();
            if (largeIn(pathname) === sessionId) return navigate("/heinzel", { replace: true });
            setParams((current) => {
              const next = new URLSearchParams(current);
              clearChatLink(next);
              return next;
            });
          }}
        />
      )}
      <span className="flex-1" />
      {!lives && (
        <Button
          ref={inside.button}
          type="button"
          variant="ghost"
          data-pane-action
          onClick={inside.toggle}
          aria-expanded={inside.open}
          className={cn("shrink-0 gap-1.5 px-2.5 font-normal", inside.open && "bg-accent text-accent-foreground")}
        >
          <Brain aria-hidden className="size-4" />
          <span className="@max-[20rem]:sr-only">{t("inside.open")}</span>
        </Button>
      )}
      {!back && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          data-pane-action
          onClick={onClose}
          aria-label={t("chat.collapse")}
          title={t("chat.collapse")}
        >
          <X aria-hidden />
        </Button>
      )}
    </div>
  );
}
