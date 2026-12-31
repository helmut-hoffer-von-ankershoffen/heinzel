// The notification center: every notice hz recorded (ADR 0043), newest first, beside the sidebar. Read state is this
// browser's: notices after the last one seen count as unread, on the bell and in the list.
import {
  AlertTriangle,
  Bell,
  BellRing,
  CalendarClock,
  CheckCheck,
  FileText,
  Gift,
  Puzzle,
  Sparkles,
  Stethoscope,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import type { SchemaNotice } from "@/api/client";
import { useNotices } from "@/api/queries";
import { standing } from "@/api/standing";
import { CountBadge } from "@/components/CountBadge";
import { NotFresh } from "@/components/common";
import { Gnome } from "@/components/Gnome";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { PaneAction, PaneTitle } from "@/components/PaneActions";
import { useNoticeLook } from "@/heinzel/useNoticeLook";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { zoneTime } from "@/lib/zoneTime";
import { useDesktopState } from "@/notifications/desktop";
import { NotificationTest } from "@/notifications/NotificationTest";

const SEEN = "hz.notify.seen";
const CHANGED = "hz:notify-seen";

function seenId(): string {
  try {
    return localStorage.getItem(SEEN) ?? "";
  } catch {
    return "";
  }
}

/** The id of the newest notice seen here; notice ids sort by time. */
export function useSeen(): [string, (id: string) => void] {
  const [seen, setSeen] = useState(seenId);
  useEffect(() => {
    const update = () => setSeen(seenId());
    window.addEventListener(CHANGED, update);
    return () => window.removeEventListener(CHANGED, update);
  }, []);
  const mark = (id: string) => {
    try {
      localStorage.setItem(SEEN, id);
    } catch {
      // Not remembered: unread again next time.
    }
    window.dispatchEvent(new Event(CHANGED));
  };
  return [seen, mark];
}

/** Re-read when a notice arrives or the stream reports a changed list. */
export function useLiveNotices() {
  const notices = useNotices();
  const { refetch } = notices;
  useEffect(() => {
    const again = () => void refetch();
    window.addEventListener("hz:notice", again);
    window.addEventListener("hz:notices", again);
    return () => {
      window.removeEventListener("hz:notice", again);
      window.removeEventListener("hz:notices", again);
    };
  }, [refetch]);
  return notices;
}

export function useUnread(): number {
  const notices = useLiveNotices();
  const [seen] = useSeen();
  return (notices.data?.notices ?? []).filter((notice) => notice.id > seen).length;
}

/** Opening a notice reads it. Read is everything up to one notice, so an older unread one keeps this one unread too. */
export function useOpened(): (id: string) => void {
  const notices = useNotices();
  const [seen, mark] = useSeen();
  return (id) => {
    const older = (notices.data?.notices ?? []).some((notice) => notice.id > seen && notice.id < id);
    if (id > seen && !older) mark(id);
  };
}

/** The bell on the sidebar's top line; `label` shows the word beside it. */
export function BellButton({ className, onOpen }: { className: string; onOpen: () => void }) {
  const unread = useUnread();
  const label = unread ? t("notify.openUnread", { count: unread }) : t("notify.open");
  return (
    <button type="button" onClick={onOpen} aria-label={label} title={label} className={cn("relative", className)}>
      <Bell aria-hidden />
      <CountBadge count={unread} className="absolute top-0.5 right-0.5" />
    </button>
  );
}

const icons = {
  draft: FileText,
  failed: AlertTriangle,
  doctor: Stethoscope,
  release: Gift,
  plugin: Puzzle,
  heinzel: Sparkles,
  calendar: CalendarClock,
  test: BellRing,
} as const;

export function when(at: string): string {
  const date = new Date(at);
  const today = new Date().toDateString() === date.toDateString();
  return today ? zoneTime(date) : date.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
}

export function NotificationPanel({ onClose, navOpen }: { onClose: () => void; navOpen: boolean }) {
  const local = isLocalServer();
  const browser = useDesktopState();
  const notices = useLiveNotices();
  const { since } = standing(notices);
  const [seen, markSeen] = useSeen();
  const opened = useOpened();
  const [kind, setKind] = useState<SchemaNotice["kind"] | "all">("all");
  const navigate = useNavigate();
  const box = useRef<HTMLElement>(null);
  usePaneFocus({ open: true, pane: box, onClose });
  const list = (notices.data?.notices ?? []).filter((notice) => kind === "all" || notice.kind === kind);
  const lookOf = useNoticeLook(notices.data?.notices ?? []);
  // Ids are strings that sort by time; the last one sorted is the newest.
  const newest =
    (notices.data?.notices ?? [])
      .map((notice) => notice.id)
      .sort()
      .at(-1) ?? "";
  const today = new Date().toDateString();
  const groups = [
    { label: t("notify.today"), items: list.filter((notice) => new Date(notice.at).toDateString() === today) },
    { label: t("notify.earlier"), items: list.filter((notice) => new Date(notice.at).toDateString() !== today) },
  ].filter((group) => group.items.length > 0);
  const kinds: (SchemaNotice["kind"] | "all")[] = [
    "all",
    "draft",
    "failed",
    "doctor",
    "release",
    "plugin",
    "test",
    "heinzel",
    "calendar",
  ];
  return (
    <>
      {/* A press beside it only closes it: the cover takes the press, so nothing under it is pressed as well. */}
      <div
        aria-hidden
        data-pane-cover=""
        className="fixed inset-0 z-[calc(var(--layer-popover)-1)]"
        onClick={onClose}
      />
      {/* A pane over the window, so in the desktop app it starts under the title bar row (0 in a browser): its header
        never meets the traffic lights or the row's drag region, and it claims no-drag (data-pane, index.css). */}
      <section
        ref={box}
        aria-label={t("notify.title")}
        data-pane
        className={cn(
          "absolute top-[calc(var(--hz-safe-area-top,env(safe-area-inset-top,0px))+var(--titlebar-height,0px))] bottom-[var(--hz-safe-area-bottom,env(safe-area-inset-bottom,0px))] z-(--layer-popover) flex w-[min(26rem,calc(100%-3.5rem))] flex-col border-r border-border bg-popover shadow-2xl",
          navOpen
            ? "left-14 sm:left-(--nav-expanded-width) sm:max-w-[calc(100%-var(--nav-expanded-width,16rem))]"
            : "left-14",
        )}
      >
        <header className="flex h-12 shrink-0 items-center pr-2 pl-4">
          <PaneTitle
            as="h2"
            chrome={
              <PaneAction ghost icon={X} onClick={onClose}>
                {t("notify.close")}
              </PaneAction>
            }
          >
            {t("notify.title")}
          </PaneTitle>
        </header>
        <div role="tablist" aria-label={t("notify.filter")} className="flex shrink-0 flex-wrap gap-1 px-3 pb-2">
          {kinds.map((item) => (
            <button
              key={item}
              type="button"
              role="tab"
              aria-selected={kind === item}
              onClick={() => setKind(item)}
              className={cn(
                "shrink-0 rounded-lg px-2.5 py-1 text-xs transition-colors hover:bg-accent/70",
                kind === item ? "bg-accent text-foreground" : "text-muted-foreground",
              )}
            >
              {t(`notify.kind.${item}`)}
            </button>
          ))}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
          {since !== null && <NotFresh since={since} />}
          {groups.length === 0 && (
            <div className="flex flex-col items-center gap-2 px-3 py-8 text-center">
              {!notices.isLoading && <Gnome state="asleep" />}
              <p className="text-sm text-muted-foreground">
                {/* A read that failed is not "nothing": only an answered list may say so. */}
                {notices.isLoading ? t("notify.loading") : t(notices.data ? "notify.empty" : "notify.readFailed")}
              </p>
            </div>
          )}
          {groups.map((group) => (
            <section key={group.label} aria-label={group.label}>
              <h3 className="px-2 pt-3 pb-1 text-ui-sm text-muted-foreground">{group.label}</h3>
              <ul className="flex flex-col gap-0.5">
                {group.items.map((notice) => {
                  const Icon = icons[notice.kind] ?? Bell;
                  const unread = notice.id > seen;
                  const look = lookOf(notice);
                  return (
                    <li key={notice.id}>
                      <button
                        type="button"
                        onClick={() => {
                          onClose();
                          opened(notice.id);
                          navigate(notice.route);
                        }}
                        className="flex w-full items-start gap-3 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-accent/70"
                      >
                        {look ? (
                          // A personal Heinzel speaks: its own figure stands where the kind's icon would.
                          <HeinzelAvatar view="bust" {...look} className="mt-0.5 size-7 shrink-0 overflow-hidden" />
                        ) : (
                          <span
                            className={cn(
                              "mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full",
                              notice.kind === "failed" ? "bg-bad/15 text-bad" : "bg-accent text-foreground/80",
                            )}
                          >
                            <Icon aria-hidden className="size-4" />
                          </span>
                        )}
                        <span className="min-w-0 flex-1">
                          <span className="flex items-baseline gap-2">
                            <span className={cn("min-w-0 text-ui [overflow-wrap:anywhere]", unread && "font-medium")}>
                              {notice.title}
                            </span>
                            <span className="ml-auto shrink-0 text-xs text-muted-foreground">{when(notice.at)}</span>
                          </span>
                          {notice.helper && (
                            <span className="mt-0.5 block text-xs text-muted-foreground [overflow-wrap:anywhere]">
                              {[notice.helper.name, notice.helper.reason].filter(Boolean).join(" · ")}
                            </span>
                          )}
                          {notice.body && (
                            <span className="mt-0.5 block text-sm whitespace-pre-line text-muted-foreground [overflow-wrap:anywhere]">
                              {notice.body}
                            </span>
                          )}
                          <span className="mt-1 block text-xs text-muted-foreground">
                            {notice.delivered_by === "daemon" && !local
                              ? t("notify.shownOnServer")
                              : notice.delivered_by
                                ? t("notify.shownBy", { by: t(`notify.by.${notice.delivered_by}`) })
                                : notice.held
                                  ? notice.held
                                  : t(browser !== "on" && !local ? "notify.saved" : "notify.waiting")}
                          </span>
                        </span>
                        {unread && (
                          <>
                            <span aria-hidden className="mt-2 size-2 shrink-0 rounded-full bg-primary" />
                            <span className="sr-only">{t("notify.unread")}</span>
                          </>
                        )}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>
        <footer className="flex max-h-[50%] shrink-0 flex-col gap-1.5 overflow-y-auto px-4 pb-2.5 text-xs text-muted-foreground">
          {local && <p className="first-letter:uppercase">{notices.data?.native}</p>}
          <NotificationTest>
            <PaneAction
              key="read"
              icon={CheckCheck}
              disabled={!newest || newest <= seen}
              onClick={() => markSeen(newest)}
            >
              {t("notify.markRead")}
            </PaneAction>
          </NotificationTest>
        </footer>
      </section>
    </>
  );
}
